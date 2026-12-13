import re
import sqlite3
from datetime import date, timedelta

from subject_store import SubjectStore, normalized_name


HEADINGS = {
    "出处": "source",
    "数据": "given_data",
    "已知数据": "given_data",
    "题目": "question",
    "解答": "solution",
    "知识点": "knowledge_points",
}
DETAILS = (
    ("出处", "source"),
    ("已知数据", "given_data"),
    ("题目", "question"),
    ("解答", "solution"),
    ("知识点", "knowledge_points"),
    ("错因", "reason"),
    ("复做日期", "review_day"),
)


class ImportCancelled(Exception):
    pass


def prompt(message: str) -> str:
    value = input(message).strip()
    if value == "/cancel":
        raise ImportCancelled
    return value


def read_sections() -> dict[str, str]:
    print("粘贴 GPT 输出，从「## 已知数据」等标题开始。另起一行输入 /done，或输入 /cancel 取消。")
    lines = []
    while True:
        line = input()
        if line.strip() == "/cancel":
            raise ImportCancelled
        if line.strip() == "/done":
            break
        lines.append(line)
    text = "\n".join(lines).strip()
    lines = text.split("\n")
    if re.fullmatch(r"```(?:[a-zA-Z]+)?", lines[0].strip()) and lines[-1].strip() == "```":
        lines = lines[1:-1]
    sections = {}
    key = None
    for line in lines:
        heading = re.fullmatch(r"#{1,3}\s+(出处|已知数据|数据|题目|解答|知识点)[:：]?", line.strip())
        if heading:
            key = HEADINGS[heading[1]]
            if key in sections:
                raise ValueError(f"「{heading[1]}」有重复标题。每次请粘贴一道题。")
            sections[key] = []
        elif key is not None:
            sections[key].append(line)
        elif line.strip():
            raise ValueError("请从「## 已知数据」或「## 题目」开始粘贴。")
    fields = {key: "\n".join(content).strip() for key, content in sections.items()}
    if not fields.get("question") or not fields.get("solution"):
        raise ValueError("请填写「## 题目」和「## 解答」。")
    return fields


def print_details(record):
    for label, key in DETAILS:
        if record[key]:
            print(f"\n{label}\n{record[key]}")


def import_mistake(store: SubjectStore):
    try:
        fields = read_sections()
        subject = normalized_name(prompt("学科（沿用 /subjects 显示的名称，或输入新学科）> "))
        if not subject:
            raise ValueError("请填写学科。")
        fields["reason"] = prompt("错因（可留空）> ")
        day = prompt("复做日期（YYYY-MM-DD、今天，回车默认明天）> ")
        if day == "今天":
            review_day = date.today()
        elif day in ("", "明天"):
            review_day = date.today() + timedelta(days=1)
        else:
            try:
                review_day = date.fromisoformat(day)
            except ValueError:
                raise ValueError("复做日期格式有误，请输入 YYYY-MM-DD。") from None
        fields["review_day"] = review_day.isoformat()
        for key in ("source", "given_data", "knowledge_points"):
            fields.setdefault(key, "")
        print(f"\n学科 {subject}")
        print_details(fields)
        if prompt("\n输入 y 确认保存，其他输入取消 > ").lower() != "y":
            raise ImportCancelled
        name, mistake_id = store.save_mistake(subject, **fields)
        print(f"已保存{name}错题 #{mistake_id}。用 /mistake show {name} | {mistake_id} 查看。")
    except (ImportCancelled, EOFError, KeyboardInterrupt):
        print("\n已取消导入。")
    except ValueError as error:
        print(f"导入失败。{error}")
    except (OSError, sqlite3.Error):
        print("导入失败。请检查学科数据库是否可写。")


def show_mistake(store: SubjectStore, argument: str):
    subject, separator, identifier = argument.rpartition("|")
    identifier = identifier.strip().removeprefix("#")
    if not separator or not subject.strip() or not re.fullmatch(r"[0-9]{1,19}", identifier):
        print("用法 /mistake show 学科名 | 错题编号")
        return
    mistake_id = int(identifier)
    if not 0 < mistake_id <= 2**63 - 1:
        print("请输入有效的错题编号。")
        return
    try:
        record = store.get_mistake(subject, mistake_id)
    except (OSError, sqlite3.Error):
        print("暂时无法读取错题库。")
        return
    if record is None:
        print(f"找不到{subject.strip()}错题 #{mistake_id}。可用 /subjects 核对学科名。")
        return
    print(f"\n{record['subject']}错题 #{mistake_id}（{'已复做' if record['done'] else '待复做'}）")
    print_details(record)
