import pandas as pd
import streamlit as st
import numpy as np
import re
import argparse
import json
from departments import department_of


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


# Re-read the data every hour so a newly published course.csv shows up
# without restarting the app.
@st.cache_data(ttl=3600)
def read_df(local=False):
    if local:
        try:
            course_df = pd.read_csv('course.csv', index_col=0, dtype=str, keep_default_na=False)
        except pd.errors.EmptyDataError:
            print('Local course.csv not found, please try `python run_app.py --force` to fetch all data available.')
    else:
        course_df = pd.read_csv(
            st.secrets['db']['url'], index_col=0, dtype=str, keep_default_na=False)
    return course_df


def pre_processing(course_df):
    course_df['Time'] = course_df.Time.apply(lambda x: x.strip())
    course_df['Classroom'] = course_df.Classroom.apply(lambda x: x.strip())
    course_df['raw_day'] = course_df['Time'].apply(
        lambda x: (re.findall(r'[\u4e00-\u9fff]+', x)))
    course_df['Day'] = course_df['raw_day'].apply(
        lambda x: ', '.join(x))
    # course_df['Period'] = course_df['Time'].apply(
    #     lambda x: re.findall(r'[^\u4e00-\u9fff]+', x)[0])
    course_df['Title'] = course_df.Title.apply(lambda x: x.strip())
    if 'Department' in course_df.columns:
        course_df['Department'] = course_df.Department.apply(lambda x: str(x).strip())
    else:  # data crawled before the Department column existed
        course_df['Department'] = course_df.Id.apply(department_of)
    # course_df['Period'] = course_df.Period.apply(lambda x: x.strip())
    return course_df


def main(local=False):

    st.set_page_config(
        page_title="Simple NTU Course Viewer",
        page_icon="🧊",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    with st.spinner('讀取資料中⋯'):
        course_df = read_df(local)
        course_df = pre_processing(course_df.copy())

    # Metadata columns written by run_app.py; not shown in the table.
    semester = course_df['Semester'].iloc[0] if 'Semester' in course_df.columns and len(course_df) else ''
    updated = course_df['Updated'].iloc[0] if 'Updated' in course_df.columns and len(course_df) else ''
    course_df = course_df.drop(columns=[c for c in ('Semester', 'Updated') if c in course_df.columns])

    if semester:
        st.title('台大 {} 課表查詢'.format(semester_title(semester)))
    else:
        st.title('台大課表查詢')
    if updated:
        st.caption('資料來源：台大上課教室看板　｜　資料更新：{}'.format(updated))

    col1, col2 = st.columns((7, 4))
    with col1:
        search_txt = st.text_input(
            '輸入課程名稱/ID/老師名稱', '')

        dept_select = st.multiselect(
            '選擇系所（可複選，可輸入關鍵字搜尋）',
            sorted(course_df['Department'].unique()))

        need_help = st.expander('需要幫忙嗎 👉')
        with need_help:
            st.markdown(
                """輸入**課程名稱**或是**課程 ID** 或是**老師名稱**。不能夠同時輸入課程名稱和老師名稱。""", unsafe_allow_html=True)

    with col2:
        valid_column = course_df.drop('raw_day', axis=1).columns
        view_options = st.multiselect(
            '選擇檢視欄位',
            list(valid_column),
            list(valid_column))

    days = ['一', '二', '三', '四', '五', '六', '七']
    # days_select = [False for i in range(7)]

    if 'days_select' not in st.session_state:
        st.session_state['days_select'] = [False for i in range(7)]

    def update_day(d):
        st.session_state['days_select'][d] = not st.session_state['days_select'][d]

    with st.form("date_picker"):
        st.write("選擇上課日")
        cols = st.columns(7)
        for i, col in enumerate(cols):
            st.session_state['days_select'][i] = col.checkbox(
                days[i])

        date_opt = st.radio("篩選條件", ('Subset', 'All Matched'))

        # Every form must have a submit button.
        submitted = st.form_submit_button("確認")
        if submitted:
            # st.write(st.session_state['days_select'])
            days_select = st.session_state['days_select']
            pass

    other_info = st.expander('其他資訊 🔗')
    with other_info:
        st.markdown("""一些常用連結：

+ [PTT NTUcourse 看板](https://www.ptt.cc/bbs/NTUcourse/index.html)
+ [Original Repo](https://github.com/hungchun0201/NTUclassCrawler)
+ [台大課程網](https://nol.ntu.edu.tw/nol/guest/index.php)

<span style="font-size: 10px">* 註：僅為小型試用版，故僅用 Streamlit 簡單製作而已。若有不週全的地方，請自行修正 🙌🏾</span>
                    """, unsafe_allow_html=True)

    df = course_df
    if dept_select:
        df = df[df['Department'].isin(dept_select)]

    def in_list(x, date_opt):
        if date_opt == 'Subset':
            if set(x).issubset(set(np.array(days)[st.session_state['days_select']])):
                return True
            else:
                return False
        else:
            if set(x) == set(np.array(days)[st.session_state['days_select']]):
                return True
            else:
                return False

    st.write("## 課表結果")
    with st.spinner("結果產生中⋯"):
        if search_txt == "" and np.sum(st.session_state['days_select']) == 0:
            display_df = df[view_options]
        else:
            if np.sum(st.session_state['days_select']) == 0:
                display_df = df[(df['Title'].str.contains(search_txt) | df['Instructor'].str.contains(
                    search_txt) | df['Id'].str.contains(search_txt))][view_options]
            else:
                display_df = df[(df['Title'].str.contains(search_txt) | df['Instructor'].str.contains(
                    search_txt) | df['Id'].str.contains(search_txt)) & df['raw_day'].apply(in_list, args=(date_opt,))][view_options]

    st.write("""<style>
    tr:hover {background-color:#50536b42;
    table {
        max-width: -moz-fit-content;
        max-width: fit-content;
        white-space: nowrap;
    }
</style>""", unsafe_allow_html=True)

    st.write(f"""<div style="overflow:scroll; justify-content: center;">
{display_df.to_html()}
</div>""", unsafe_allow_html=True)

    # <div class="styledTable" style="overflow:scroll">
    # </div>

    st.balloons()
    # pd.set_option('display.max_colwidth', 40)


if __name__ == '__main__':
    args = parse_args()
    if args.local:
        main(local=True)
    else:
        main()
