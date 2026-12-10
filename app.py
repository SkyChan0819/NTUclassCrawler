"""台大偷跑課表整理小工具：網頁版。

Shows the pre-crawled course.csv with the same layout as the desktop GUI
(crawl_tk.py): filters in the sidebar, a sortable table and Excel export.
"""
import argparse
import io
import re

import pandas as pd
import streamlit as st

from departments import department_of, matches_department

APP_TITLE = '台大偷跑課表整理小工具'
DAYS = ['一', '二', '三', '四', '五', '六']
PERIOD_ORDER = {p: i for i, p in enumerate(
    ['0', '1', '2', '3', '4', '5', '6', '7', '8', '9', '10', 'A', 'B', 'C', 'D'])}

# Same columns and headings as the desktop GUI.
COLUMNS = {
    'Id': '課程識別碼',
    'Class': '班次',
    'Title': '課程名稱',
    'Instructor': '授課教師',
    'Department': '系所',
    'Classroom': '教室',
    'Time': '時間',
}
EXCEL_WIDTHS = [14, 7, 32, 12, 24, 15, 28]


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "-l", "--local", help="Deploy your site locally", action="store_true")
    return parser.parse_args()


def semester_title(semester):
    """'1152' -> '115 學年度第 2 學期'."""
    semester = str(semester).strip()
    if len(semester) == 4 and semester.isdigit():
        return '{} 學年度第 {} 學期'.format(int(semester[:3]), semester[3])
    return semester


def time_sort_key(text):
    """Sort "一2,3,4 三3,4" by first day, then first period."""
    match = re.match(r'([一二三四五六日])([0-9A-D]+)', text)
    if not match:
        return (99, 99)
    day = DAYS.index(match[1]) if match[1] in DAYS else 6
    return (day, PERIOD_ORDER.get(match[2], 99))


# Re-read the data every hour so a newly published course.csv shows up
# without restarting the app.
@st.cache_data(ttl=3600)
def read_df(local=False):
    source = 'course.csv' if local else st.secrets['db']['url']
    return pd.read_csv(source, index_col=0, dtype=str, keep_default_na=False)


def department_option(course_id):
    """Menu label "code name", e.g. "921 電機工程學系", so the menu sorts by code."""
    prefix = str(course_id).strip()[:3]
    name = department_of(course_id)
    return '{} {}'.format(prefix, '其他' if name.startswith('其他') else name)


def prepare(course_df):
    """Clean the data and split off metadata written by run_app.py."""
    df = course_df.copy()
    for column in df.columns:
        df[column] = df[column].astype(str).str.strip()
    # Always derive the department from the course id, so updates to
    # departments.py apply without re-crawling the published data.
    df['Department'] = df['Id'].apply(department_of)
    df['DeptOption'] = df['Id'].apply(department_option)
    semester = df['Semester'].iloc[0] if 'Semester' in df.columns and len(df) else ''
    updated = df['Updated'].iloc[0] if 'Updated' in df.columns and len(df) else ''
    df['days'] = df['Time'].apply(lambda t: set(re.findall(r'[一二三四五六日]', t)))
    df['search'] = df[['Id', 'Title', 'Instructor', 'Classroom', 'Time']].agg(' '.join, axis=1)
    df['sort_key'] = df['Time'].apply(time_sort_key)
    df = df.sort_values('sort_key', kind='stable')
    return df, semester, updated


def to_excel(table):
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
        table.to_excel(writer, index=False, sheet_name='課表')
        sheet = writer.sheets['課表']
        for i, width in enumerate(EXCEL_WIDTHS):
            sheet.column_dimensions[sheet.cell(row=1, column=i + 1).column_letter].width = width
        sheet.freeze_panes = 'A2'
    return buffer.getvalue()


def clear_filters():
    st.session_state['keyword'] = ''
    st.session_state['departments'] = []
    st.session_state['days'] = DAYS
    st.session_state['day_mode'] = DAY_MODES[0]


DAY_MODES = ['上課日都在勾選範圍內', '至少一天在勾選範圍內']

STYLE = """
<style>
/* Sidebar as a white card, like the desktop GUI. */
section[data-testid="stSidebar"] > div { background: #ffffff; }
section[data-testid="stSidebar"] { border-right: 1px solid #d9dce1; }
.app-title { font-size: 1.35rem; font-weight: 700; color: #1f2937; margin: 0 0 .15rem 0; }
.muted { color: #6b7280; font-size: .82rem; line-height: 1.5; }
.section { font-weight: 700; font-size: .95rem; color: #1f2937; margin: .4rem 0 .2rem 0; }
.count { color: #6b7280; font-size: .95rem; padding-top: .45rem; text-align: right; }
.page-title { font-size: 1.6rem; font-weight: 700; color: #1f2937; margin-bottom: 0; }
div[data-testid="stMainBlockContainer"], .block-container { padding-top: 2.2rem; }
section[data-testid="stSidebar"] hr { margin: .7rem 0; }
/* Weekday toggles: solid blue when selected, like the desktop GUI. */
[data-testid="stButtonGroup"] button[data-variant="pills"] {
    border-radius: 6px; min-width: 2.4rem; justify-content: center; }
[data-testid="stButtonGroup"] button[data-variant="pills"][aria-pressed="true"] {
    background: #1d4ed8; border-color: #1d4ed8; color: #ffffff; }
[data-testid="stButtonGroup"] button[data-variant="pills"][aria-pressed="true"] * { color: #ffffff; }
</style>
"""


def sidebar(df, semester, updated):
    with st.sidebar:
        st.markdown('<div class="app-title">{}</div>'.format(APP_TITLE), unsafe_allow_html=True)
        info = '資料來源：台大上課教室看板'
        if semester:
            info += '<br>學期：{}'.format(semester_title(semester))
        if updated:
            info += '<br>資料更新：{}'.format(updated)
        st.markdown('<div class="muted">{}</div>'.format(info), unsafe_allow_html=True)
        st.divider()

        st.markdown('<div class="section">篩選結果（即時）</div>', unsafe_allow_html=True)
        st.text_input('關鍵字', key='keyword', placeholder='課名、老師、教室或課號',
                      help='以空白分隔多個關鍵字，會找出同時符合的課。')

        departments = sorted(df['DeptOption'].unique())
        st.multiselect('系所', departments, key='departments', placeholder='全部系所',
                       help='可複選；依系所代碼排序，點選後輸入代碼或名稱可搜尋。')

        st.pills('上課日', DAYS, selection_mode='multi', key='days')
        st.radio('上課日條件', DAY_MODES, key='day_mode', label_visibility='collapsed')

        st.button('清除篩選', on_click=clear_filters, use_container_width=True)

        st.divider()
        with st.expander('常用連結'):
            st.markdown('- [台大課程網](https://nol.ntu.edu.tw/nol/guest/index.php)\n'
                        '- [PTT NTUcourse 看板](https://www.ptt.cc/bbs/NTUcourse/index.html)\n'
                        '- [Original Repo](https://github.com/hungchun0201/NTUclassCrawler)')


def apply_filters(df):
    shown = df
    keywords = st.session_state.get('keyword', '').split()
    for word in keywords:
        shown = shown[shown['search'].str.contains(word, regex=False)]
    departments = st.session_state.get('departments') or []
    if departments:
        shown = shown[shown['DeptOption'].isin(departments)]
    days = set(st.session_state.get('days') or [])
    if len(days) < len(DAYS) and len(shown):
        if st.session_state.get('day_mode') == DAY_MODES[1]:
            mask = shown['days'].apply(lambda d: bool(d & days))
        else:
            mask = shown['days'].apply(lambda d: bool(d) and d <= days)
        shown = shown[mask.astype(bool)]
    return shown


def main(local=False):
    st.set_page_config(page_title=APP_TITLE, page_icon='📚', layout='wide',
                       initial_sidebar_state='expanded')
    st.markdown(STYLE, unsafe_allow_html=True)

    with st.spinner('讀取資料中⋯'):
        df, semester, updated = prepare(read_df(local))

    if 'days' not in st.session_state:
        clear_filters()
    sidebar(df, semester, updated)
    shown = apply_filters(df)
    table = shown[list(COLUMNS)].rename(columns=COLUMNS)

    title = '台大 {} 課表'.format(semester_title(semester)) if semester else '台大課表'
    head, count, export = st.columns([6, 2, 1.3], vertical_alignment='center')
    head.markdown('<div class="page-title">{}</div>'.format(title), unsafe_allow_html=True)
    if len(shown) == len(df):
        count.markdown('<div class="count">共 {} 門課</div>'.format(len(df)), unsafe_allow_html=True)
    else:
        count.markdown('<div class="count">顯示 {} / {} 門課</div>'.format(len(shown), len(df)),
                       unsafe_allow_html=True)
    export.download_button('匯出 Excel', data=to_excel(table) if len(table) else b'',
                           file_name='NTU_courses_{}.xlsx'.format(semester or 'result'),
                           mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                           disabled=not len(table), use_container_width=True)

    if len(table):
        # Fit the height to the rows (no block of empty rows), up to 640 px.
        height = min(640, 35 * (len(table) + 1) + 3)
        st.dataframe(table, hide_index=True, use_container_width=True, height=height,
                     column_config={
                         '課程識別碼': st.column_config.TextColumn(width=105),
                         '班次': st.column_config.TextColumn(width=55),
                         '課程名稱': st.column_config.TextColumn(width=260),
                         '授課教師': st.column_config.TextColumn(width=90),
                         '系所': st.column_config.TextColumn(width=170),
                         '教室': st.column_config.TextColumn(width=110),
                         '時間': st.column_config.TextColumn(width=170),
                     })
    else:
        st.info('沒有符合條件的課程，請調整左側的篩選條件或按「清除篩選」。')

    st.markdown('<div class="muted">提示：點欄位標題可排序；左側搜尋欄可用左上角的箭頭收合，或拖曳邊緣調整寬度；'
                '「匯出 Excel」會匯出目前顯示的課程。</div>', unsafe_allow_html=True)


if __name__ == '__main__':
    args = parse_args()
    main(local=args.local)
