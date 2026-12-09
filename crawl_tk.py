"""台大偷跑課表整理小工具：圖形介面。

Crawls the classroom board (上課教室看板) in a background thread and shows
the courses in a sortable, filterable table.
"""
import ctypes
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, ttk

import pandas as pd
import requests

import board
from departments import DEPARTMENTS, matches_department

APP_TITLE = '台大偷跑課表整理小工具'

COLUMNS = [
    # (key, heading, width, stretch, anchor)
    ('id', '課程識別碼', 100, False, 'w'),
    ('cls', '班次', 50, False, 'center'),
    ('title', '課程名稱', 230, True, 'w'),
    ('teacher', '授課教師', 84, False, 'w'),
    ('dept', '系所', 170, True, 'w'),
    ('room', '教室', 104, False, 'w'),
    ('time', '時間', 240, True, 'w'),
]
HEADINGS = {key: heading for key, heading, *_ in COLUMNS}

COLORS = {
    'bg': '#f3f4f6',
    'card': '#ffffff',
    'border': '#d9dce1',
    'text': '#1f2937',
    'muted': '#6b7280',
    'accent': '#1d4ed8',
    'accent_hover': '#1e40af',
    'accent_pressed': '#1e3a8a',
    'accent_light': '#dbeafe',
    'stripe': '#f8fafc',
    'danger': '#b91c1c',
}

FONT_CANDIDATES = [
    'Microsoft JhengHei UI', 'Microsoft JhengHei',  # Windows
    'PingFang TC', 'Heiti TC',                      # macOS
    'Noto Sans CJK TC', 'Noto Sans TC', 'Source Han Sans TC',
    'WenQuanYi Micro Hei',                          # Linux
]


def enable_high_dpi():
    """Render sharply on high-resolution Windows screens.

    Without this, Windows draws the window at 96 DPI and stretches it,
    which makes text blurry. Must run before the Tk window is created.
    """
    if sys.platform != 'win32':
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def open_folder(path):
    folder = os.path.dirname(os.path.abspath(path))
    if sys.platform == 'win32':
        os.startfile(folder)
    elif sys.platform == 'darwin':
        subprocess.Popen(['open', folder])
    else:
        subprocess.Popen(['xdg-open', folder])


def crawl_worker(params, events, cancel):
    """Runs in a background thread; reports through the events queue."""
    session = requests.Session()
    try:
        days = params['days']
        page_count = None
        done = 0
        for week in days:
            page = 1
            while True:
                if cancel.is_set():
                    events.put(('done', True))
                    return
                courses, count = board.fetch_page(
                    session, params['semester'], params['building'], week, page)
                if page_count is None:
                    page_count = count
                    events.put(('total', page_count * len(days)))
                done += 1
                events.put(('courses', courses))
                events.put(('progress', done, '正在抓取星期{}，第 {}/{} 頁'.format(
                    board.DAYS[week - 1], page, page_count)))
                if page >= page_count:
                    break
                page += 1
        events.put(('done', False))
    except requests.RequestException as error:
        events.put(('error', '無法連線到上課教室看板，請確認網路後再試一次。\n\n{}'.format(error)))
    except Exception as error:
        events.put(('error', '抓取資料時發生錯誤：\n\n{}'.format(error)))


class App:

    def __init__(self, root):
        self.root = root
        self.records = {}          # (id, cls) -> course dict
        self.semesters = []
        self.buildings = []        # list of (value, label)
        self.sort_column = None
        self.sort_reverse = False
        self.events = queue.Queue()
        self.cancel = threading.Event()
        self.worker = None
        self.running = False

        self.scale = root.winfo_fpixels('1i') / 96.0
        self.setup_style()
        self.build_ui()
        self.set_running(False)
        self.update_counts()
        self.load_options()
        self.root.after(100, self.poll_events)

    # ------------------------------------------------------------------ #
    # Style
    # ------------------------------------------------------------------ #
    def px(self, value):
        return int(round(value * self.scale))

    def setup_style(self):
        families = set(tkfont.families(self.root))
        family = next((f for f in FONT_CANDIDATES if f in families), None)
        for name in ('TkDefaultFont', 'TkTextFont', 'TkMenuFont', 'TkHeadingFont'):
            font = tkfont.nametofont(name)
            if family:
                font.configure(family=family)
            font.configure(size=10)
        base = tkfont.nametofont('TkDefaultFont')
        self.font_bold = base.copy()
        self.font_bold.configure(weight='bold')
        self.font_title = base.copy()
        self.font_title.configure(size=15, weight='bold')
        self.font_section = base.copy()
        self.font_section.configure(size=10, weight='bold')
        self.font_small = base.copy()
        self.font_small.configure(size=9)

        c = COLORS
        style = ttk.Style(self.root)
        style.theme_use('clam')
        self.root.configure(background=c['bg'])
        style.configure('.', background=c['bg'], foreground=c['text'],
                        bordercolor=c['border'], focuscolor=c['accent'])
        style.configure('TFrame', background=c['bg'])
        style.configure('Card.TFrame', background=c['card'])
        style.configure('TLabel', background=c['bg'])
        style.configure('Card.TLabel', background=c['card'])
        style.configure('Title.TLabel', background=c['card'], font=self.font_title)
        style.configure('Section.TLabel', background=c['card'], font=self.font_section)
        style.configure('Muted.TLabel', background=c['card'], foreground=c['muted'],
                        font=self.font_small)
        style.configure('Status.TLabel', background=c['bg'], foreground=c['muted'])
        style.configure('Count.TLabel', background=c['card'], foreground=c['muted'])
        style.configure('Empty.TLabel', background=c['card'], foreground=c['muted'],
                        font=self.font_section)
        style.configure('Card.TCheckbutton', background=c['card'])
        style.map('Card.TCheckbutton', background=[('active', c['card'])])

        flat = dict(lightcolor=c['card'], darkcolor=c['card'], bordercolor=c['border'])
        pad = (self.px(10), self.px(6))
        style.configure('TButton', padding=pad, background=c['card'], relief='flat', **flat)
        style.map('TButton', background=[('disabled', c['bg']), ('pressed', c['border']),
                                         ('active', c['accent_light'])])
        style.configure('Accent.TButton', padding=pad, background=c['accent'],
                        foreground='white', bordercolor=c['accent'], lightcolor=c['accent'],
                        darkcolor=c['accent'], font=self.font_bold)
        style.map('Accent.TButton',
                  background=[('disabled', '#93a8d8'), ('pressed', c['accent_pressed']),
                              ('active', c['accent_hover'])],
                  foreground=[('disabled', '#eef2ff')],
                  lightcolor=[('disabled', '#93a8d8'), ('active', c['accent_hover'])],
                  darkcolor=[('disabled', '#93a8d8'), ('active', c['accent_hover'])])

        # Weekday toggles: pill buttons that turn blue when selected.
        style.configure('Day.Toolbutton', padding=(self.px(9), self.px(4)), anchor='center',
                        background=c['bg'], foreground=c['muted'], relief='flat', **flat)
        style.map('Day.Toolbutton',
                  background=[('selected', c['accent']), ('active', c['accent_light'])],
                  foreground=[('selected', 'white')],
                  lightcolor=[('selected', c['accent'])], darkcolor=[('selected', c['accent'])],
                  bordercolor=[('selected', c['accent'])])

        for orient in ('Vertical', 'Horizontal'):
            style.configure(orient + '.TScrollbar', background=c['border'], troughcolor=c['card'],
                            arrowcolor=c['muted'], gripcount=0, relief='flat',
                            arrowsize=self.px(12), **flat)
            style.map(orient + '.TScrollbar', background=[('active', '#b8bec8')])

        style.configure('TCombobox', padding=self.px(4), arrowsize=self.px(13),
                        background=c['card'], arrowcolor=c['muted'], **flat)
        style.map('TCombobox', fieldbackground=[('readonly', c['card'])],
                  selectbackground=[('readonly', c['card'])],
                  selectforeground=[('readonly', c['text'])])
        style.configure('TEntry', padding=self.px(5), **flat)
        style.map('TEntry', bordercolor=[('focus', c['accent'])])
        style.map('TCombobox', bordercolor=[('focus', c['accent'])])

        row_height = int(base.metrics('linespace') * 1.9)
        style.configure('Treeview', background=c['card'], fieldbackground=c['card'],
                        rowheight=row_height, borderwidth=0)
        style.map('Treeview', background=[('selected', c['accent_light'])],
                  foreground=[('selected', c['text'])])
        style.configure('Treeview.Heading', background=c['bg'], font=self.font_bold,
                        padding=(self.px(8), self.px(6)), relief='flat')
        style.map('Treeview.Heading', background=[('active', c['accent_light'])])
        style.configure('Horizontal.TProgressbar', background=c['accent'],
                        troughcolor=c['border'], thickness=self.px(8), borderwidth=0,
                        lightcolor=c['accent'], darkcolor=c['accent'])

    # ------------------------------------------------------------------ #
    # Layout
    # ------------------------------------------------------------------ #
    def build_ui(self):
        root = self.root
        root.title(APP_TITLE)
        root.geometry('{}x{}'.format(self.px(1280), self.px(780)))
        root.minsize(self.px(980), self.px(600))
        root.columnconfigure(1, weight=1)
        root.rowconfigure(0, weight=1)

        outer = self.px(14)
        sidebar = ttk.Frame(root, style='Card.TFrame', padding=self.px(18))
        sidebar.grid(row=0, column=0, sticky='ns', padx=(outer, self.px(8)), pady=(outer, self.px(8)))
        main = ttk.Frame(root, style='Card.TFrame', padding=self.px(14))
        main.grid(row=0, column=1, sticky='nsew', padx=(0, outer), pady=(outer, self.px(8)))
        status = ttk.Frame(root, padding=(outer, 0, outer, self.px(10)))
        status.grid(row=1, column=0, columnspan=2, sticky='ew')

        self.build_sidebar(sidebar)
        self.build_main(main)
        self.build_status(status)

    def build_sidebar(self, parent):
        field_gap = (self.px(14), self.px(4))
        parent.columnconfigure(0, weight=1)

        ttk.Label(parent, text=APP_TITLE, style='Title.TLabel').grid(sticky='w')
        ttk.Label(parent, text='資料來源：台大上課教室看板', style='Muted.TLabel').grid(
            sticky='w', pady=(self.px(2), self.px(6)))

        ttk.Separator(parent).grid(sticky='ew', pady=(self.px(6), 0))
        ttk.Label(parent, text='查詢範圍', style='Section.TLabel').grid(sticky='w', pady=field_gap)

        ttk.Label(parent, text='學期', style='Card.TLabel').grid(sticky='w')
        self.semester_box = ttk.Combobox(parent, state='readonly', width=24)
        self.semester_box.grid(sticky='ew', pady=(self.px(4), 0))

        ttk.Label(parent, text='建物／學院', style='Card.TLabel').grid(sticky='w', pady=field_gap)
        self.building_box = ttk.Combobox(parent, state='readonly', width=24)
        self.building_box.grid(sticky='ew')

        ttk.Label(parent, text='上課日', style='Card.TLabel').grid(sticky='w', pady=field_gap)
        days_frame = ttk.Frame(parent, style='Card.TFrame')
        days_frame.grid(sticky='w')
        self.day_vars = []
        for i, day in enumerate(board.DAYS):
            var = tk.BooleanVar(value=True)
            ttk.Checkbutton(days_frame, text=day, variable=var, style='Day.Toolbutton',
                            width=2).grid(row=0, column=i, padx=(0, self.px(5)))
            self.day_vars.append(var)

        ttk.Label(parent, text='查詢全校約需 10 分鐘，\n只查一個學院會快很多。',
                  style='Muted.TLabel', justify='left').grid(
            sticky='w', pady=(self.px(14), 0))

        buttons = ttk.Frame(parent, style='Card.TFrame')
        buttons.grid(sticky='ew', pady=(self.px(12), 0))
        buttons.columnconfigure(0, weight=3)
        buttons.columnconfigure(1, weight=2)
        self.start_button = ttk.Button(buttons, text='開始搜尋', style='Accent.TButton',
                                       command=self.start_crawl)
        self.start_button.grid(row=0, column=0, sticky='ew', padx=(0, self.px(6)))
        self.stop_button = ttk.Button(buttons, text='停止', command=self.stop_crawl)
        self.stop_button.grid(row=0, column=1, sticky='ew')

    def build_main(self, parent):
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(1, weight=1)

        toolbar = ttk.Frame(parent, style='Card.TFrame')
        toolbar.grid(row=0, column=0, sticky='ew', pady=(0, self.px(10)))
        toolbar.columnconfigure(1, weight=2)
        toolbar.columnconfigure(3, weight=2)

        ttk.Label(toolbar, text='關鍵字', style='Card.TLabel').grid(row=0, column=0, padx=(0, self.px(6)))
        self.keyword_var = tk.StringVar()
        self.keyword_var.trace_add('write', lambda *_: self.refresh_table())
        keyword = ttk.Entry(toolbar, textvariable=self.keyword_var)
        keyword.grid(row=0, column=1, sticky='ew', padx=(0, self.px(14)))

        ttk.Label(toolbar, text='系所', style='Card.TLabel').grid(row=0, column=2, padx=(0, self.px(6)))
        self.dept_choices = ['全部系所'] + ['{} {}'.format(code, name)
                                         for code, name in DEPARTMENTS.items()]
        self.dept_box = ttk.Combobox(toolbar, values=self.dept_choices)
        self.dept_box.set('全部系所')
        self.dept_box.grid(row=0, column=3, sticky='ew', padx=(0, self.px(14)))
        self.dept_box.bind('<KeyRelease>', self.on_dept_typed)
        self.dept_box.bind('<<ComboboxSelected>>', lambda e: self.refresh_table())
        self.dept_box.bind('<FocusIn>', self.on_dept_focus)

        self.count_label = ttk.Label(toolbar, text='', style='Count.TLabel')
        self.count_label.grid(row=0, column=4, padx=(0, self.px(14)))
        self.export_button = ttk.Button(toolbar, text='匯出 Excel', command=self.export)
        self.export_button.grid(row=0, column=5)

        ttk.Label(parent, text='提示：關鍵字可搜尋課名、老師、教室或課號，以空白分隔多個關鍵字；點欄位標題可排序；Ctrl+C 複製選取的列。',
                  style='Muted.TLabel').grid(row=2, column=0, sticky='w', pady=(self.px(8), 0))

        table = ttk.Frame(parent, style='Card.TFrame')
        table.grid(row=1, column=0, sticky='nsew')
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        keys = [key for key, *_ in COLUMNS]
        self.tree = ttk.Treeview(table, columns=keys, show='headings', selectmode='extended')
        for key, heading, width, stretch, anchor in COLUMNS:
            self.tree.heading(key, text=heading, anchor=anchor,
                              command=lambda k=key: self.sort_by(k))
            self.tree.column(key, width=self.px(width), minwidth=self.px(48),
                             stretch=stretch, anchor=anchor)
        self.tree.tag_configure('odd', background=COLORS['stripe'])
        yscroll = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        xscroll = ttk.Scrollbar(table, orient='horizontal', command=self.tree.xview)
        self.tree.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        self.tree.grid(row=0, column=0, sticky='nsew')
        yscroll.grid(row=0, column=1, sticky='ns')
        xscroll.grid(row=1, column=0, sticky='ew')
        self.tree.bind('<Control-c>', self.copy_selection)
        self.tree.bind('<Command-c>', self.copy_selection)

        self.empty_label = ttk.Label(table, style='Empty.TLabel', justify='center',
                                     text='尚無資料\n\n在左側選擇學期與範圍後，按「開始搜尋」')

    def build_status(self, parent):
        parent.columnconfigure(0, weight=1)
        self.status_label = ttk.Label(parent, text='', style='Status.TLabel')
        self.status_label.grid(row=0, column=0, sticky='w')
        self.progress = ttk.Progressbar(parent, mode='determinate', length=self.px(260))
        self.progress.grid(row=0, column=1, sticky='e')

    # ------------------------------------------------------------------ #
    # Options
    # ------------------------------------------------------------------ #
    def load_options(self):
        self.set_status('正在讀取學期清單⋯')
        self.start_button.configure(state='disabled')

        def work():
            try:
                options = board.fetch_options(requests.Session())
                self.events.put(('options', options))
            except Exception as error:
                self.events.put(('options_error', str(error)))

        threading.Thread(target=work, daemon=True).start()

    def apply_options(self, options):
        semesters, buildings = options
        self.semesters = semesters
        self.buildings = buildings
        self.semester_box.configure(values=[label for _, label in semesters])
        self.building_box.configure(values=[label for _, label in buildings])
        if semesters:
            self.semester_box.current(0)
        if buildings:
            self.building_box.current(0)
        self.start_button.configure(state='normal', text='開始搜尋')
        self.set_status('就緒。選擇學期與範圍後按「開始搜尋」。')

    # ------------------------------------------------------------------ #
    # Crawling
    # ------------------------------------------------------------------ #
    def start_crawl(self):
        if not self.semesters:  # options failed to load: retry
            self.load_options()
            return
        days = [i + 1 for i, var in enumerate(self.day_vars) if var.get()]
        if not days:
            messagebox.showwarning(APP_TITLE, '請至少勾選一個上課日。')
            return
        params = {
            'semester': self.semesters[self.semester_box.current()][0],
            'building': self.buildings[self.building_box.current()][0],
            'days': days,
        }
        self.records.clear()
        self.refresh_table()
        self.progress.configure(value=0, maximum=1)
        self.cancel = threading.Event()
        self.events = queue.Queue()
        self.worker = threading.Thread(target=crawl_worker,
                                       args=(params, self.events, self.cancel), daemon=True)
        self.worker.start()
        self.set_running(True)
        self.set_status('正在連線⋯')

    def stop_crawl(self):
        self.cancel.set()
        self.stop_button.configure(state='disabled')
        self.set_status('正在停止⋯')

    def set_running(self, running):
        self.running = running
        for widget in (self.semester_box, self.building_box):
            widget.configure(state='disabled' if running else 'readonly')
        self.start_button.configure(state='disabled' if running else 'normal')
        self.stop_button.configure(state='normal' if running else 'disabled')
        self.update_export_state()

    def poll_events(self):
        """Apply worker events on the GUI thread (Tk is not thread-safe)."""
        new_rows = []
        try:
            for _ in range(200):
                event = self.events.get_nowait()
                kind = event[0]
                if kind == 'courses':
                    for course in event[1]:
                        key, is_new, changed = board.merge_course(self.records, course)
                        if changed:
                            new_rows.append(key)
                elif kind == 'total':
                    self.progress.configure(maximum=event[1])
                elif kind == 'progress':
                    self.progress.configure(value=event[1])
                    self.set_status('{}　已找到 {} 門課'.format(event[2], len(self.records)))
                elif kind == 'done':
                    self.finish(cancelled=event[1])
                elif kind == 'error':
                    self.finish(error=event[1])
                elif kind == 'options':
                    self.apply_options(event[1])
                elif kind == 'options_error':
                    self.start_button.configure(state='normal', text='重新連線')
                    self.set_status('無法讀取學期清單。', error=True)
                    messagebox.showerror(APP_TITLE, '無法連線到上課教室看板，請確認網路後按「重新連線」。\n\n'
                                         + event[1])
        except queue.Empty:
            pass
        if new_rows:
            self.add_rows(new_rows)
        self.root.after(100, self.poll_events)

    def finish(self, cancelled=False, error=None):
        self.set_running(False)
        if self.sort_column:
            self.refresh_table()
        if error:
            self.set_status('發生錯誤，已停止。已找到 {} 門課。'.format(len(self.records)), error=True)
            messagebox.showerror(APP_TITLE, error)
        elif cancelled:
            self.set_status('已停止。已找到 {} 門課。'.format(len(self.records)))
        else:
            self.progress.configure(value=self.progress['maximum'])
            self.set_status('完成！共 {} 門課。可用上方的關鍵字與系所篩選，或匯出 Excel。'.format(
                len(self.records)))

    # ------------------------------------------------------------------ #
    # Table
    # ------------------------------------------------------------------ #
    def dept_query(self):
        text = self.dept_box.get().strip()
        if text in ('', '全部系所'):
            return ''
        if text in self.dept_choices:
            return text.split(' ')[0]
        return text

    def on_dept_typed(self, event):
        if event.keysym in ('Up', 'Down', 'Escape', 'Tab'):
            return
        text = self.dept_box.get().strip()
        if text in ('', '全部系所'):
            self.dept_box.configure(values=self.dept_choices)
        else:
            self.dept_box.configure(values=['全部系所'] + [
                choice for choice in self.dept_choices[1:]
                if matches_department(choice.split(' ')[0], text)])
        self.refresh_table()

    def on_dept_focus(self, event):
        if self.dept_box.get() == '全部系所':
            self.dept_box.selection_range(0, 'end')

    def filters(self):
        return self.keyword_var.get().split(), self.dept_query()

    @staticmethod
    def visible(record, keywords, dept):
        if dept and not matches_department(record['id'], dept):
            return False
        haystack = ' '.join((record['id'], record['title'], record['teacher'],
                             record['room'], record['time']))
        return all(word in haystack for word in keywords)

    @staticmethod
    def row_values(record):
        return [record[key] for key, *_ in COLUMNS]

    def add_rows(self, keys):
        keywords, dept = self.filters()
        row = len(self.tree.get_children())
        for key in keys:
            record = self.records[key]
            iid = '\t'.join(key)
            if self.tree.exists(iid):
                self.tree.item(iid, values=self.row_values(record))
            elif self.visible(record, keywords, dept):
                self.tree.insert('', 'end', iid=iid, values=self.row_values(record),
                                 tags=('odd' if row % 2 else '',))
                row += 1
        self.update_counts()

    def sorted_records(self):
        records = list(self.records.values())
        if self.sort_column == 'time':
            records.sort(key=lambda r: board.time_sort_key(r['time']), reverse=self.sort_reverse)
        elif self.sort_column:
            records.sort(key=lambda r: r[self.sort_column], reverse=self.sort_reverse)
        return records

    def refresh_table(self):
        keywords, dept = self.filters()
        self.tree.delete(*self.tree.get_children())
        row = 0
        for record in self.sorted_records():
            if self.visible(record, keywords, dept):
                self.tree.insert('', 'end', iid='\t'.join((record['id'], record['cls'])),
                                 values=self.row_values(record),
                                 tags=('odd' if row % 2 else '',))
                row += 1
        self.update_counts()

    def sort_by(self, column):
        if self.sort_column == column:
            self.sort_reverse = not self.sort_reverse
        else:
            self.sort_column, self.sort_reverse = column, False
        for key, heading, *_ in COLUMNS:
            arrow = ''
            if key == self.sort_column:
                arrow = ' ▼' if self.sort_reverse else ' ▲'
            self.tree.heading(key, text=heading + arrow)
        self.refresh_table()

    def update_counts(self):
        shown = len(self.tree.get_children())
        total = len(self.records)
        if total == 0:
            self.count_label.configure(text='')
            self.empty_label.place(relx=0.5, rely=0.45, anchor='center')
        else:
            self.empty_label.place_forget()
            if shown == total:
                self.count_label.configure(text='共 {} 門課'.format(total))
            else:
                self.count_label.configure(text='顯示 {} / {} 門課'.format(shown, total))
        self.update_export_state()

    def update_export_state(self):
        has_rows = bool(self.tree.get_children())
        self.export_button.configure(
            state='normal' if has_rows and not self.running else 'disabled')

    def rows_for(self, iids):
        # Read from self.records, not the tree: Tk turns "00" into 0.
        return [self.row_values(self.records[tuple(iid.split('\t'))]) for iid in iids]

    def copy_selection(self, event=None):
        rows = self.rows_for(self.tree.selection())
        if not rows:
            return 'break'
        lines = ['\t'.join(HEADINGS[key] for key, *_ in COLUMNS)]
        lines += ['\t'.join(str(v) for v in row) for row in rows]
        self.root.clipboard_clear()
        self.root.clipboard_append('\n'.join(lines))
        self.set_status('已複製 {} 列到剪貼簿。'.format(len(rows)))
        return 'break'

    def export_rows(self, path):
        """Write the rows currently shown in the table to an Excel file."""
        rows = self.rows_for(self.tree.get_children())
        df = pd.DataFrame(rows, columns=[HEADINGS[key] for key, *_ in COLUMNS])
        with pd.ExcelWriter(path, engine='openpyxl') as writer:
            df.to_excel(writer, index=False, sheet_name='課表')
            sheet = writer.sheets['課表']
            for i, (key, heading, width, *_) in enumerate(COLUMNS):
                letter = sheet.cell(row=1, column=i + 1).column_letter
                sheet.column_dimensions[letter].width = max(8, width / 7)
            sheet.freeze_panes = 'A2'
        return len(rows)

    def export(self):
        if not self.tree.get_children():
            return
        semester = self.semester_box.get() or 'result'
        path = filedialog.asksaveasfilename(
            parent=self.root, title='匯出 Excel', defaultextension='.xlsx',
            initialfile='台大課表_{}.xlsx'.format(semester),
            filetypes=[('Excel 活頁簿', '*.xlsx')])
        if not path:
            return
        try:
            count = self.export_rows(path)
        except Exception as error:
            messagebox.showerror(APP_TITLE, '無法儲存檔案（檔案是否正在 Excel 中開啟？）\n\n{}'.format(error))
            return
        self.set_status('已匯出 {} 門課到 {}'.format(count, path))
        if messagebox.askyesno(APP_TITLE, '已匯出 {} 門課。\n\n要開啟檔案所在的資料夾嗎？'.format(count)):
            try:
                open_folder(path)
            except Exception:
                pass

    def set_status(self, text, error=False):
        self.status_label.configure(text=text,
                                    foreground=COLORS['danger'] if error else COLORS['muted'])


def main():
    enable_high_dpi()
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()
