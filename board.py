"""Access to NTU's classroom board (上課教室看板).

Shared by the GUI. Every function takes a requests.Session so callers can
reuse connections.
"""
import json
import re

from bs4 import BeautifulSoup

from departments import department_of

BASE_URL = 'https://gra206.aca.ntu.edu.tw/classrm/index.php/acarm/webcr-use1-new'
TIMEOUT = 60

DAYS = '一二三四五六'
# (period, start time) in class order.
PERIODS = [
    ('0', '7:10'), ('1', '8:10'), ('2', '9:10'), ('3', '10:20'),
    ('4', '11:20'), ('5', '12:20'), ('6', '13:20'), ('7', '14:20'),
    ('8', '15:30'), ('9', '16:30'), ('10', '17:30'), ('A', '18:25'),
    ('B', '19:20'), ('C', '20:15'), ('D', '21:10'),
]
PERIOD_ORDER = {period: i for i, (period, _) in enumerate(PERIODS)}


def _minutes(hhmm):
    hours, minutes = hhmm.strip().split(':')
    return int(hours) * 60 + int(minutes)


def transform_time(text):
    """"(一) 9:10~12:10" -> "一2,3,4".

    The end time may be the real end of the last period (current site) or
    the start of the last period (older data); every period that starts
    inside [start, end] is included. Unparsable text is returned as is.
    """
    match = re.match(r'\s*\((.)\)\s*(\d{1,2}:\d{2})\s*~\s*(\d{1,2}:\d{2})', text)
    if not match:
        return text
    day, start, end = match[1], _minutes(match[2]), _minutes(match[3])
    periods = [p for p, t in PERIODS if start <= _minutes(t) <= end]
    if not periods:
        return text
    return day + ','.join(periods)


def time_sort_key(text):
    """Sort key for "一2,3,4 三3,4": by first day, then first period."""
    match = re.match(r'([一二三四五六日])([0-9A-D]+)', text)
    if not match:
        return (99, 99, text)
    day = DAYS.index(match[1]) if match[1] in DAYS else 7
    return (day, PERIOD_ORDER.get(match[2], 99), text)


def fetch_options(session):
    """Return (semesters, buildings) as lists of (value, label)."""
    response = session.get(BASE_URL, timeout=TIMEOUT)
    response.encoding = 'utf-8'
    soup = BeautifulSoup(response.text, 'html.parser')

    def options(select_id):
        select = soup.find(id=select_id)
        if select is None:
            raise RuntimeError('網站格式改變，找不到 {} 選單'.format(select_id))
        return [(o.get('value', o.text).strip(), o.text.strip())
                for o in select.find_all('option')]

    return options('SYearDDL'), options('BuildingDDL')


def fetch_page(session, semester, building, week, page):
    """Fetch one page of the board.

    Returns (courses, page_count). Each course is a dict with the keys
    id, cls, title, teacher, dept, room, time. A course that meets several
    times appears once per meeting; merge them with merge_course.
    """
    response = session.get(BASE_URL, timeout=TIMEOUT, params={
        'Type': '1',
        'page': str(page),
        'SYearDDL': semester,
        'BuildingDDL': building,
        'Week': str(week),
        'Capacity': '1',
        'SelectButton': '查詢',
    })
    response.encoding = 'utf-8'
    html = response.text

    page_count = 1
    soup = BeautifulSoup(html, 'html.parser')
    table = soup.find(id='ClassTimeGV')
    if table is not None:
        numbers = [int(n) for n in re.findall(r'\d+', table.find_all('tr')[-1].get_text())]
        if numbers:
            page_count = max(numbers)

    match = re.search(r'timeDT\s*=\s*(.*?}])\s*;', html, re.S)
    if not match:
        if 'timeDT' in html:
            raise RuntimeError('網站格式改變，無法解析課程資料')
        return [], page_count

    courses = []
    for classroom in json.loads(match[1]):
        for key, session_info in classroom.items():
            if key in ('Item', 'Msg') or not isinstance(session_info, dict):
                continue
            for info in session_info.get('Info', [])[:1]:
                courses.append({
                    'id': info['cr_cono'].strip(),
                    'cls': (info['cr_clas'] or '').strip() or '00',
                    'title': info['cr_cnam'].strip(),
                    'teacher': info['cr_tenam'].strip(),
                    'dept': department_of(info['cr_cono']),
                    'room': info['cr_no'].strip(),
                    'time': transform_time(info['cr_time']),
                })
    return courses, page_count


def merge_course(records, course):
    """Add course to records (dict keyed by (id, cls)).

    Returns (key, is_new, changed).
    """
    key = (course['id'], course['cls'])
    if key not in records:
        records[key] = dict(course)
        return key, True, True
    record = records[key]
    if course['time'] in record['time'].split(' '):
        return key, False, False
    record['time'] = ' '.join(sorted(record['time'].split(' ') + [course['time']],
                                     key=time_sort_key))
    return key, False, True
