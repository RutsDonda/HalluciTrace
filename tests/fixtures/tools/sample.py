import os
import sqlite3
import subprocess

import not_a_real_package
import yaml


def run(user: str, conn: sqlite3.Connection) -> int:
    unused = 1
    conn.execute("SELECT * FROM t WHERE name = '" + user + "'")
    subprocess.run("ls " + user, shell=True)
    eval(user)
    yaml.load(user)
    total: int = "not a number"
    return undefined_name + len(os.sep)
