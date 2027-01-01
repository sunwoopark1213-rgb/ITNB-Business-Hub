import storage, shutil, subprocess

last_failure = ""
from contextlib import closing
from pathlib import Path
from datetime import date, datetime
from threading import Lock, Thread
from collections import defaultdict
import json, sqlite3, os, time, logging

lock = Lock()


def upgrade(db):
    db.executescript("""
    create table if not exists audit(id integer primary key,stamp text default (datetime('now','localtime')),actor text,event text,subject text);
    create table if not exists revisions(id integer primary key,rid integer,actor text,stamp text default (datetime('now','localtime')),action text,payload text);
    create table if not exists auth(login text primary key,epoch integer default 0,reset integer default 0,access text default '{}');
    create table if not exists attempts(login text,ts integer);
    create table if not exists entries(quote integer,side text,record integer unique,primary key(quote,side));
    """)


def log(db, user, event, subject=""):
    db.execute(
        "insert into audit(actor,event,subject) values(?,?,?)",
        (user, event, str(subject)[:150]),
    )


def backup(path, auto=False):
    with lock:
        ext = ".dump" if storage.dsn else ".db"
        folder = path.parent / (path.stem + "-backups")
        folder.mkdir(mode=0o700, exist_ok=True)
        now = datetime.now()
        target = folder / (
            now.strftime("daily-%Y%m%d" if auto else "manual-%Y%m%d-%H%M%S-%f") + ext
        )
        if not auto or not target.exists():
            tmp = target.with_suffix(".partial")
            if storage.dsn:
                storage.dump(tmp)
            else:
                with closing(sqlite3.connect(path)) as source, closing(
                    sqlite3.connect(tmp)
                ) as copy:
                    if auto and not source.execute("select 1 from users").fetchone():
                        return None
                    source.backup(copy)
                    if copy.execute("pragma integrity_check").fetchone()[0] != "ok":
                        raise ValueError("백업 무결성 오류")
            tmp.replace(target)
            for old in sorted(folder.glob("daily-????????" + ext))[:-14]:
                old.unlink()
        remote = os.getenv("HUB_BACKUP_DIR")
        if remote and path.stem != "demo":
            folder = Path(remote)
            if not folder.is_dir():
                raise OSError("백업 경로 연결 확인")
            dest = folder / target.name
            if not dest.exists():
                tmp = dest.with_suffix(".partial")
                shutil.copyfile(target, tmp)
                if tmp.stat().st_size != target.stat().st_size:
                    raise OSError("복사 오류")
                tmp.replace(dest)
        return target


def schedule(path):
    def loop():
        global last_failure
        while True:
            try:
                backup(path, True)
                last_failure = ""
            except Exception:
                last_failure = str(datetime.now())[:19]
                logging.exception("자동 백업 실패")
            time.sleep(600)

    Thread(target=loop, daemon=True).start()


def restore(path, filename):
    if storage.dsn:
        raise ValueError("PostgreSQL 복원은 pg_restore를 사용하세요.")
    folder = path.parent / (path.stem + "-backups")
    source = folder / filename
    if filename not in [f.name for f in folder.glob("*.db") if not f.is_symlink()]:
        raise ValueError("백업 파일을 확인하세요.")
    with closing(sqlite3.connect(source)) as src:
        if src.execute("pragma integrity_check").fetchone()[0] != "ok":
            raise ValueError("백업 손상")
        for table in ("records", "users"):
            src.execute(f"select * from {table} limit 1")
        if path.exists():
            backup(path)
        with closing(sqlite3.connect(path)) as db:
            src.backup(db)
            upgrade(db)
            log(db, "local", "복원", filename)
            db.commit()


def finance(rows, month="", pid=None):
    values = defaultdict(lambda: dict.fromkeys(["매출", "매입", "비용", "이익"], 0))
    monthly = defaultdict(lambda: dict.fromkeys(["매출", "매입", "비용", "이익"], 0))
    total = dict.fromkeys(["매출", "매입", "비용", "이익"], 0)
    for x in rows["거래 원장"]:
        if pid and x["사업"] != pid:
            continue
        period = x["거래일"][:7]
        typ = x["유형"]
        amount = x["수량"] * x["단가"]
        for target in (
            [monthly[period], values[x["사업"]], total]
            if not month or month == period
            else [monthly[period]]
        ):
            target[typ] += amount
            target["이익"] += amount if typ == "매출" else -amount
    return total, values, sorted(monthly.items(), reverse=True)


def history(db, actor, rid, action):
    db.execute(
        "insert into revisions(rid,actor,action,payload) select id,?,?,payload from records where id=?",
        (actor, action, rid),
    )


if __name__ == "__main__":
    root = Path(os.getenv("HUB_HOME", Path.home() / ".itnb-hub"))
    choice = input("DB 선택 (demo / hub) > ").strip()
    if choice not in ("demo", "hub"):
        raise SystemExit("DB 이름을 확인하세요.")
    import socket

    port = 8766 if choice == "demo" else 8765
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            raise SystemExit("실행 중인 서버를 먼저 종료하세요.")
    path = root / (choice + ".db")
    files = sorted((root / (path.stem + "-backups")).glob("*.db"), reverse=True)
    for i, f in enumerate(files, 1):
        print(i, f.name)
    if files:
        idx = int(input("복원할 번호 > "))
        if (
            1 <= idx <= len(files)
            and input(f"서버 종료 후 {path.name} 복원 확인 (YES) > ") == "YES"
        ):
            restore(path, files[idx - 1].name)
            print("복원 완료")
    else:
        print("백업이 없습니다.")
