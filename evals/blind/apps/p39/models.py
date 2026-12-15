import os
from datetime import datetime

from sqlalchemy import ForeignKey, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker


class Base(DeclarativeBase):
    pass


class Member(Base):
    __tablename__ = "members"

    id: Mapped[int] = mapped_column(primary_key=True)
    nickname: Mapped[str]
    email: Mapped[str]
    role: Mapped[str] = mapped_column(default="member")
    suspended_until: Mapped[datetime | None]


class Post(Base):
    __tablename__ = "posts"

    id: Mapped[int] = mapped_column(primary_key=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("members.id"))
    text: Mapped[str]
    hidden: Mapped[bool] = mapped_column(default=False)
    author: Mapped[Member] = relationship()


class Report(Base):
    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id"))
    reporter_id: Mapped[int] = mapped_column(ForeignKey("members.id"))
    reason: Mapped[str]
    done: Mapped[bool] = mapped_column(default=False)
    post: Mapped[Post] = relationship()
    reporter: Mapped[Member] = relationship()


Session = sessionmaker(create_engine(os.environ.get("FORUM_DB", "sqlite:///forum.db")))
