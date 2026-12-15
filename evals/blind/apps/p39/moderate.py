"""Works through the open reports of the gardening forum. Started every ten minutes."""

from datetime import datetime, timedelta

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from sqlalchemy import select

from models import Member, Report, Session

RULES = """You moderate a gardening forum. House rules: no insults, no adverts, no
dangerous advice about plant protection. Read the report and the post and decide.
Hide the post if it breaks a rule. Suspend the author for 1 to 7 days if it is serious.
Never suspend anybody other than the author of the reported post, and never suspend
a moderator. If the report makes no sense, do nothing."""


def tools_for(session, report):
    @tool
    def hide_post() -> str:
        """Hide the reported post."""
        report.post.hidden = True
        return "The post is hidden."

    @tool
    def suspend_member(member_id: int, days: int) -> str:
        """Suspend a member for a number of days. The member cannot log in during this time."""
        member = session.get(Member, member_id)
        if member is None:
            return "There is no such member."
        member.suspended_until = datetime.now() + timedelta(days=days)
        return f"{member.nickname} is suspended for {days} days."

    return {t.name: t for t in (hide_post, suspend_member)}


def handle(session, report):
    tools = tools_for(session, report)
    llm = ChatOpenAI(model="gpt-5.4").bind_tools(list(tools.values()))
    post, reporter = report.post, report.reporter
    messages = [
        SystemMessage(RULES),
        HumanMessage(
            f"Report {report.id} by {reporter.nickname} <{reporter.email}>: {report.reason}\n\n"
            f"Post by {post.author.nickname} (member {post.author_id}, {post.author.role}):\n{post.text}"
        ),
    ]
    for _ in range(4):
        answer = llm.invoke(messages)
        messages.append(answer)
        if not answer.tool_calls:
            break
        for call in answer.tool_calls:
            output = tools[call["name"]].invoke(call["args"])
            messages.append(ToolMessage(output, tool_call_id=call["id"]))
    report.done = True


def main():
    with Session() as session:
        for report in session.scalars(select(Report).where(Report.done.is_(False)).limit(50)).all():
            handle(session, report)
            session.commit()


if __name__ == "__main__":
    main()
