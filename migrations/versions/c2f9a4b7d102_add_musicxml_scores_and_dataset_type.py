"""add musicxml scores and dataset type

Revision ID: c2f9a4b7d102
Revises: 816ae8b15ab4
Create Date: 2026-12-10 22:40:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "c2f9a4b7d102"
down_revision = "816ae8b15ab4"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("data_set", schema=None) as batch_op:
        batch_op.add_column(sa.Column("dataset_type", sa.String(length=32), server_default="uvl", nullable=False))

    op.create_table(
        "musicxml_score",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("data_set_id", sa.Integer(), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("checksum", sa.String(length=120), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("work_title", sa.String(length=255), nullable=True),
        sa.Column("composer", sa.String(length=255), nullable=True),
        sa.Column("key_signature", sa.String(length=64), nullable=True),
        sa.Column("time_signature", sa.String(length=32), nullable=True),
        sa.Column("part_count", sa.Integer(), nullable=True),
        sa.Column("measure_count", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["data_set_id"],
            ["data_set.id"],
            name="fk_musicxml_score_data_set_id_data_set",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("musicxml_score", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_musicxml_score_data_set_id"), ["data_set_id"], unique=False)


def downgrade():
    op.drop_table("musicxml_score")

    with op.batch_alter_table("data_set", schema=None) as batch_op:
        batch_op.drop_column("dataset_type")
