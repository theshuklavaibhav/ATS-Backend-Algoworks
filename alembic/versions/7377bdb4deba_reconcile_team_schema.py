"""reconcile_team_schema

Revision ID: 7377bdb4deba
Revises: a508f7d7a230
Create Date: 2026-11-22 09:15:11.291563

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '7377bdb4deba'
down_revision: Union[str, Sequence[str], None] = 'a508f7d7a230'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('analysis_jobs', sa.Column('jd_title', sa.String(length=255), nullable=True))
    op.add_column('analysis_jobs', sa.Column('section_weights', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text('\'{"skills": 35, "experience": 35, "education": 15, "certifications": 15}\'::jsonb'), nullable=False))
    op.alter_column('analysis_jobs', 'jd_text',
               existing_type=sa.TEXT(),
               nullable=False)
    op.alter_column('analysis_jobs', 'jd_file_path',
               existing_type=sa.VARCHAR(length=500),
               type_=sa.Text(),
               existing_nullable=True)
    op.alter_column('analysis_jobs', 'status',
               existing_type=sa.VARCHAR(length=32),
               type_=sa.String(length=20),
               existing_nullable=False)
    op.drop_index(op.f('ix_analysis_jobs_user_id'), table_name='analysis_jobs')
    op.create_index('idx_analysis_jobs_user_id', 'analysis_jobs', ['user_id', sa.literal_column('created_at DESC')], unique=False)
    op.alter_column('reports', 'file_path',
               existing_type=sa.VARCHAR(length=500),
               type_=sa.Text(),
               existing_nullable=False)
    op.create_unique_constraint('reports_resume_id_key', 'reports', ['resume_id'])
    op.add_column('resume_scores', sa.Column('candidate_name', sa.String(length=255), nullable=True))
    op.alter_column('resume_scores', 'overall_score',
               existing_type=sa.DOUBLE_PRECISION(precision=53),
               type_=sa.Numeric(precision=5, scale=2),
               existing_nullable=False)
    op.alter_column('resume_scores', 'verdict',
               existing_type=sa.VARCHAR(length=32),
               type_=sa.String(length=20),
               existing_nullable=False)
    op.alter_column('resume_scores', 'summary',
               existing_type=sa.TEXT(),
               nullable=True)
    op.alter_column('resume_scores', 'education_score',
               existing_type=sa.DOUBLE_PRECISION(precision=53),
               type_=sa.Numeric(precision=5, scale=2),
               existing_nullable=False)
    op.alter_column('resume_scores', 'experience_score',
               existing_type=sa.DOUBLE_PRECISION(precision=53),
               type_=sa.Numeric(precision=5, scale=2),
               existing_nullable=False)
    op.alter_column('resume_scores', 'skills_score',
               existing_type=sa.DOUBLE_PRECISION(precision=53),
               type_=sa.Numeric(precision=5, scale=2),
               existing_nullable=False)
    op.alter_column('resume_scores', 'certifications_score',
               existing_type=sa.DOUBLE_PRECISION(precision=53),
               type_=sa.Numeric(precision=5, scale=2),
               existing_nullable=False)
    op.drop_index(op.f('ix_resume_scores_resume_id'), table_name='resume_scores')
    op.create_index('idx_resume_scores_overall_desc', 'resume_scores', [sa.literal_column('overall_score DESC')], unique=False)
    op.create_index('idx_resume_scores_resume_id', 'resume_scores', ['resume_id'], unique=False)
    op.create_unique_constraint('resume_scores_resume_id_key', 'resume_scores', ['resume_id'])
    op.alter_column('resumes', 'file_path',
               existing_type=sa.VARCHAR(length=500),
               type_=sa.Text(),
               existing_nullable=False)
    op.alter_column('resumes', 'file_type',
               existing_type=sa.VARCHAR(length=32),
               type_=sa.String(length=10),
               existing_nullable=False)
    op.alter_column('resumes', 'status',
               existing_type=sa.VARCHAR(length=32),
               type_=sa.String(length=20),
               existing_nullable=False)
    op.drop_index(op.f('ix_resumes_job_id'), table_name='resumes')
    op.create_index('idx_resumes_job_id', 'resumes', ['job_id'], unique=False)
    op.alter_column('users', 'name',
               existing_type=sa.VARCHAR(length=255),
               type_=sa.String(length=150),
               existing_nullable=False)
    op.alter_column('users', 'password_hash',
               existing_type=sa.VARCHAR(length=255),
               type_=sa.Text(),
               existing_nullable=False)


def downgrade() -> None:
    op.alter_column('users', 'password_hash',
               existing_type=sa.Text(),
               type_=sa.VARCHAR(length=255),
               existing_nullable=False)
    op.alter_column('users', 'name',
               existing_type=sa.String(length=150),
               type_=sa.VARCHAR(length=255),
               existing_nullable=False)
    op.drop_index('idx_resumes_job_id', table_name='resumes')
    op.create_index(op.f('ix_resumes_job_id'), 'resumes', ['job_id'], unique=False)
    op.alter_column('resumes', 'status',
               existing_type=sa.String(length=20),
               type_=sa.VARCHAR(length=32),
               existing_nullable=False)
    op.alter_column('resumes', 'file_type',
               existing_type=sa.String(length=10),
               type_=sa.VARCHAR(length=32),
               existing_nullable=False)
    op.alter_column('resumes', 'file_path',
               existing_type=sa.Text(),
               type_=sa.VARCHAR(length=500),
               existing_nullable=False)
    op.drop_constraint('resume_scores_resume_id_key', 'resume_scores', type_='unique')
    op.drop_index('idx_resume_scores_resume_id', table_name='resume_scores')
    op.drop_index('idx_resume_scores_overall_desc', table_name='resume_scores')
    op.create_index(op.f('ix_resume_scores_resume_id'), 'resume_scores', ['resume_id'], unique=True)
    op.alter_column('resume_scores', 'certifications_score',
               existing_type=sa.Numeric(precision=5, scale=2),
               type_=sa.DOUBLE_PRECISION(precision=53),
               existing_nullable=False)
    op.alter_column('resume_scores', 'skills_score',
               existing_type=sa.Numeric(precision=5, scale=2),
               type_=sa.DOUBLE_PRECISION(precision=53),
               existing_nullable=False)
    op.alter_column('resume_scores', 'experience_score',
               existing_type=sa.Numeric(precision=5, scale=2),
               type_=sa.DOUBLE_PRECISION(precision=53),
               existing_nullable=False)
    op.alter_column('resume_scores', 'education_score',
               existing_type=sa.Numeric(precision=5, scale=2),
               type_=sa.DOUBLE_PRECISION(precision=53),
               existing_nullable=False)
    op.alter_column('resume_scores', 'summary',
               existing_type=sa.TEXT(),
               nullable=False)
    op.alter_column('resume_scores', 'verdict',
               existing_type=sa.String(length=20),
               type_=sa.VARCHAR(length=32),
               existing_nullable=False)
    op.alter_column('resume_scores', 'overall_score',
               existing_type=sa.Numeric(precision=5, scale=2),
               type_=sa.DOUBLE_PRECISION(precision=53),
               existing_nullable=False)
    op.drop_column('resume_scores', 'candidate_name')
    op.drop_constraint('reports_resume_id_key', 'reports', type_='unique')
    op.alter_column('reports', 'file_path',
               existing_type=sa.Text(),
               type_=sa.VARCHAR(length=500),
               existing_nullable=False)
    op.drop_index('idx_analysis_jobs_user_id', table_name='analysis_jobs')
    op.create_index(op.f('ix_analysis_jobs_user_id'), 'analysis_jobs', ['user_id'], unique=False)
    op.alter_column('analysis_jobs', 'status',
               existing_type=sa.String(length=20),
               type_=sa.VARCHAR(length=32),
               existing_nullable=False)
    op.alter_column('analysis_jobs', 'jd_file_path',
               existing_type=sa.Text(),
               type_=sa.VARCHAR(length=500),
               existing_nullable=True)
    op.alter_column('analysis_jobs', 'jd_text',
               existing_type=sa.TEXT(),
               nullable=True)
    op.drop_column('analysis_jobs', 'section_weights')
    op.drop_column('analysis_jobs', 'jd_title')
