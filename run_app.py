import argparse
import datetime
import os
import os.path
import subprocess
import sys

import pandas as pd
import requests

import board


class App():

    def __init__(self):
        self.parser()
        self.run_args()

    def parser(self):

        parser = argparse.ArgumentParser(prog='python3 run_app.py', description='''

This program utilizes the work from Hung-Chun Lin as it helps users crawl data from "classroom management system (上課教室看板)" and then deploy the data with Streamlit.

The information may be out-of-date after a while, so users may have to re-run the program to ensure you're keeping up with the latest information.

Make sure you've installed all the requirements needed before deployment. Use `pip install -r requirements` if you haven't already.

The data are all from https://gra206.aca.ntu.edu.tw/classrm/index.php/acarm/webcr-use1-new.
''', epilog="© Brian L. Chen", formatter_class=argparse.RawTextHelpFormatter)

        parser.add_argument(
            "--semester", help='Select the semester you want to query, e.g. 1152.\n"latest" (default) uses the newest semester on the website.',
            default="latest")

        parser.add_argument(
            "--toCSV", help="Export csv file", action="store_true")

        parser.add_argument(
            "-d", "--deploy", help="Deploy your site locally", action="store_true")

        parser.add_argument(
            "-f", "--force", help="Override current course.xlsx file", action="store_true")

        parser.add_argument(
            "--min-courses", type=int, default=100, dest="min_courses",
            help="Refuse to write course.csv if fewer courses were found\n(protects published data when the website is down). Default: 100.")

        self.args = parser.parse_args()

    def resolve_semester(self):
        if self.args.semester != 'latest':
            return self.args.semester
        semesters, _ = board.fetch_options(requests.Session())
        if not semesters:
            sys.exit('Could not find any semester on the website.')
        semester = semesters[0][0]
        print(f'Latest semester on the website: {semester}')
        return semester

    def crawl(self):
        self.semester = self.resolve_semester()
        subprocess.run([sys.executable, 'crawl.py', '-b', '%', '--save', 'course.xlsx',
                        '--semester', self.semester], check=True)

    def to_csv(self):
        df = pd.read_excel('course.xlsx', index_col=0, engine='openpyxl', dtype=str)
        if len(df) < self.args.min_courses:
            sys.exit(f'Only {len(df)} courses found (minimum {self.args.min_courses}); '
                     'course.csv was not changed.')
        # crawl.py pads values with spaces for terminal display; store clean values.
        for column in df.columns:
            df[column] = df[column].fillna('').str.strip().str.strip('　')
        semester = getattr(self, 'semester', None) or self.args.semester
        if semester != 'latest':
            df['Semester'] = semester
        df['Updated'] = datetime.date.today().isoformat()
        df.to_csv('course.csv')
        print(f'course.csv file generated successfully ({len(df)} courses)')

    def run_args(self):
        if not os.path.isfile('course.xlsx'):
            print('course.xlsx not found. Now crawling data...')
            self.crawl()
        elif self.args.force:
            self.crawl()
        else:
            print(f'course.xlsx file already exists')

        if self.args.toCSV:
            self.to_csv()

        if self.args.deploy:
            print('Ready to deploy...')
            if not os.path.isfile('course.csv') or self.args.force:
                self.to_csv()

            subprocess.run([sys.executable, '-m', 'streamlit', 'run', 'app.py', '--', '-l'])


if __name__ == '__main__':
    app = App()
