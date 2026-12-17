import requests
from bs4 import BeautifulSoup
import re
import pandas as pd
import time
import argparse
import ast
import json
from concurrent.futures import ThreadPoolExecutor
from departments import department_of, matches_department

BASE_URL = 'https://gra206.aca.ntu.edu.tw/classrm/index.php/acarm/webcr-use1-new'
REQUEST_TIMEOUT = 60  # seconds


class Crawler():

    def __init__(self):
        self.periodDict = {
            "7:10": "0",
            "8:10": "1",
            "9:10": "2",
            "10:20": "3",
            "11:20": "4",
            "12:20": "5",
            "13:20": "6",
            "14:20": "7",
            "15:30": "8",
            "16:30": "9",
            "17:30": "10",
            "18:25": "A",
            "19:20": "B",
            "20:15": "C",
            "21:10": "D",
        }
        self.periodKey = list(self.periodDict.keys())
        # OrderedDict(sorted(self.periodDict.items(), key=lambda t: t[0]))
        self.parser()
        self.session = requests.Session()
        self.session.mount('https://', requests.adapters.HTTPAdapter(
            pool_connections=self.args.workers, pool_maxsize=self.args.workers))

    def parser(self):

        def parseOptArgs(str):
            if str == None:
                return {}
            pieces = str.split(',')
            opts = {}
            for p in pieces:
                if '=' in p:
                    key, val = p.split('=')
                else:
                    key, val = p, 1
                opts[key] = val
            return opts

        parser = argparse.ArgumentParser(prog='python3 crawl.py', description='''

        This is a program that can crawl data of classes in next semester from
        "classroom management system(上課教室看板)". With this program, you can arrange your classes before they come out at NTU online. While the information is not quite
        complete on the website, it is still a useful and helpful tool if you want to
        organize the curriculum for next semester in advance. The reference link is
        http://gra206.aca.ntu.edu.tw/classrm/index.php/acarm/webcr-use1-new.

        ''', epilog="Designed by Hung-Chun,Lin.", formatter_class=argparse.RawTextHelpFormatter)

        parser.add_argument(
            "--semester", help="Select the semester you want to query", default="1101")

        parser.add_argument(
            "--delay-time", help="Set the delay time between each request", type=float, default=0, dest="delay")

        parser.add_argument(
            "--workers", help="Number of pages fetched at the same time (default 4)", type=int, default=4)

        parser.add_argument(
            "--retries", help="Attempts per page before giving up (default 5)", type=int, default=5)

        parser.add_argument(
            "-p", "--page", help="Assign the maximum page of each day.", type=int)

        parser.add_argument(
            "-s", "--save", help='''Store the result. You can specify your filename.
Please use .xlsx as filename extension.''', const="result.xlsx", action="store", nargs="?")

#         parser.add_argument(
#             "-s", "--save", help='''Store the result. You can specify your filename.
# Please use .xls or .xlsx as filename extension.''', const="result.csv", action="store", nargs="?")

        parser.add_argument(
            "-b", help='''Specify the building you want to query.
If the building belongs to a college(ex:College of Electrical Engineering and Computer Science),
use the code of that college(ex:9),or simply type the name of the building(ex:博雅).
The percentage sign means search for all buildings.''', default=9, dest="building",
            choices=["1", "2", "3", "4", "5", "6", "7", "8", "9", "A",
                     "B", "共同", "普通", "新生", "綜合", "博雅", "%"]
        )
        parser.add_argument(
            "-d", "--dept", help='''Only keep courses of these departments. Comma separated
department codes or names, e.g. "921", "9210", "電機", "資工,電機".
Names may be abbreviated ("資工" matches "資訊工程學系").
Courses of a department can be in any building, so use it with "-b %%".''', default="")

        parser.add_argument(
            "--search-opt", dest="searchOpt", help='''
Comma separated values to specifiy search options e.g. "Title=積體電路,Classroom=電二"
The avaliable args include:
    "Id": Curriculum Identity Number
    "Class": The class number. If the course is teached by only one teacher, it is set to 00
    "Title": Course title
    "Instructor": Teacher name
    "Classroom": Schedule Classroom
    "Time": The time of course
    "Department": Department name

For example, if you type "--search-opt Title=積體電路,Classroom=電二", you may get the following result:
            Id Class        Title Instructor Classroom    Time
0  943U0010    00       積體電路測試        李建模     電二146  二2,3,4
1  921U9590    00  電力電子與積體電路控制        陳景然     電二225  二7,8,9
2  943U0120    00     射頻積體電路設計        陳怡然     電二104  三2,3,4
3  90140500    00       積體電路設計        盧奕璋     電二229  三7,8,9
4  942U0120    00     微波積體電路專題        林坤佑     電二101  四7,8,9
        '''
        )

        args = parser.parse_args()
        args.searchOpt = parseOptArgs(args.searchOpt)
        self.args = args

    def transformTime(self, time):
        # Format: "(一) 9:10~12:10". The end time may be either the real end
        # of the last period (current site) or the start of the last period
        # (older data). Take every period that starts inside [start, end].
        def toMinutes(t):
            h, m = t.strip().split(':')
            return int(h) * 60 + int(m)

        match = re.match(r'\s*\((.)\)\s*(\d{1,2}:\d{2})\s*~\s*(\d{1,2}:\d{2})', time)
        if not match:
            return time
        day, start, end = match[1], toMinutes(match[2]), toMinutes(match[3])
        periods = [self.periodDict[k] for k in self.periodKey
                   if start <= toMinutes(k) <= end]
        if not periods:
            return time
        return day + ','.join(periods)

    def getMaximumPage(self):
        for attempt in range(1, self.args.retries + 1):
            try:
                doc = self.session.get(BASE_URL, timeout=REQUEST_TIMEOUT, params={
                    'Type': '1', 'page': '1', 'SYearDDL': self.args.semester,
                    'BuildingDDL': self.args.building, 'Week': '1',
                    'Capacity': '1', 'SelectButton': '查詢'})
                doc.raise_for_status()
                doc.encoding = 'UTF-8'
                soup = BeautifulSoup(doc.text, 'html.parser')
                table = soup.find(id="ClassTimeGV")
                last_row = table.find_all("tr")[-1].find("td")
                self.args.page = len(last_row.find_all())
                return
            except (requests.RequestException, AttributeError, IndexError) as error:
                print("Page count: attempt {}/{} failed ({})".format(
                    attempt, self.args.retries, error), flush=True)
                if attempt == self.args.retries:
                    raise
                time.sleep(min(60, 5 * 2 ** (attempt - 1)))

    def fetchPage(self, week, page):
        """Return the timeDT list of one page, retrying when the site is slow
        or answers with an incomplete page (it sometimes does under load)."""
        last_error = None
        for attempt in range(1, self.args.retries + 1):
            try:
                doc = self.session.get(BASE_URL, timeout=REQUEST_TIMEOUT, params={
                    'Type': '1',
                    'page': str(page),
                    'SYearDDL': self.args.semester,
                    'BuildingDDL': self.args.building,
                    'Week': str(week),
                    'Capacity': '1',
                    'SelectButton': '查詢'
                })
                doc.raise_for_status()
                doc.encoding = 'UTF-8'
                soup = BeautifulSoup(doc.text, 'lxml')
                scripts = soup.select("#ContentPlaceHolder1 > script")
                # All course data in this page can be found in variable timeDT
                map_search = scripts and re.search(
                    r'timeDT\s*=\s*(.*?}])\s*;', str(scripts[0]), re.S)
                if not map_search:
                    raise ValueError("page has no course data (timeDT)")
                time.sleep(self.args.delay)
                return json.loads(map_search[1])
            except (requests.RequestException, ValueError) as error:
                last_error = error
                print("Day {} page {}: attempt {}/{} failed ({})".format(
                    week, page, attempt, self.args.retries, error), flush=True)
                if attempt < self.args.retries:
                    time.sleep(min(60, 5 * 2 ** (attempt - 1)))
        raise RuntimeError("Day {} page {}: still failing after {} attempts: {}".format(
            week, page, self.args.retries, last_error))

    def checkSearchOpts(self, dict):
        if(not self.args.searchOpt):
            return True
        else:
            for key in self.args.searchOpt:
                if(self.args.searchOpt[key] not in dict[key]):
                    return False
            else:
                print(dict)
                return True

    def crawl(self):

        class_info = []
        if(not self.args.page):
            self.getMaximumPage()

        jobs = [(week, page) for week in range(1, 7)  # Monday to Saturday
                for page in range(1, self.args.page + 1)]
        # Fetch pages in parallel; results come back in (week, page) order, so
        # the output is the same as a one-by-one crawl.
        pool = ThreadPoolExecutor(max_workers=max(1, self.args.workers))
        try:
            for (week, page), course_info in zip(jobs, pool.map(lambda job: self.fetchPage(*job), jobs)):
                for classroom in course_info:
                    if(len(classroom.keys())==2):
                        continue
                    Sessions = list(classroom.keys())
                    Sessions.remove("Item")
                    Sessions.remove("Msg")
                    for session in Sessions:
                        course = classroom[session]["Info"][0]
                        # Add class number.
                        # some class is instructed by only one prof,so there is no class number.
                        if(not (course['cr_clas'] or '').strip()):
                            course['cr_clas'] = "00"
                        # else:
                        #     # bad course
                        #     continue

                        dict = {
                            "Id": course['cr_cono'],  # Curriculum Identity Number
                            "Class": course['cr_clas'],
                            "Title": course['cr_cnam'],  # Course title
                            "Instructor": course['cr_tenam'],
                            "Classroom": course['cr_no'],  # Schedule Classroom
                            "Time": course['cr_time'],
                            "Department": department_of(course['cr_cono']),
                        }
                        dict["Time"] = self.transformTime(dict["Time"])

                        if(not matches_department(dict["Id"], self.args.dept)):
                            continue
                        if(not self.checkSearchOpts(dict)):
                            continue

                        # check whether is the same class
                        endloop = False

                        for old_dict in class_info:
                            if(old_dict["Id"] == dict["Id"] and old_dict["Class"] == dict["Class"]):
                                endloop = True
                                if(dict["Time"] in old_dict["Time"]):
                                    break
                                else:
                                    old_dict["Time"] = old_dict["Time"] + \
                                        ' '+dict["Time"]
                                    break
                        if(endloop):
                            continue

                        class_info.append(dict)

                print("========== Got", len(
                    class_info), "courses information, until Page", page, "and Day", week, "==========")
        finally:
            # Stop the remaining downloads at once if a page failed for good.
            pool.shutdown(wait=True, cancel_futures=True)

        select_df = pd.DataFrame(class_info)
        if(not select_df.empty):
            select_df["Id"] = select_df["Id"].map(lambda x: '%-8s' % x)
            select_df["Class"] = select_df["Class"].map(lambda x: '%-2s' % x)
            select_df["Title"] = select_df["Title"].map(
                lambda x: x.ljust(13, chr(12288)))
            select_df["Instructor"] = select_df["Instructor"].map(
                lambda x: x.ljust(4, chr(12288)))
            select_df["Classroom"] = select_df["Classroom"].map(
                lambda x: '{0:{1}<6}'.format(x, chr(12288)))
            select_df["Time"] = select_df["Time"].map(
                lambda x: '{0:{1}<8}'.format(x, chr(12288)))
        pd.set_option("display.max_rows", None, "display.max_columns", None)
        print(select_df)
        if(self.args.save):
            try:
                select_df.to_excel(self.args.save)
            except:
                print("Bad Filename!!! \nWarning:You probably did not install openpyxl first, type \"pip install openpyxl\" to install the package.")
                return


if __name__ == '__main__':
    crawler = Crawler()
    crawler.crawl()
