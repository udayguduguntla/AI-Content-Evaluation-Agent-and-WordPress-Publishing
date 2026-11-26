CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'writer')),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS wordpress_sites (
    id UUID PRIMARY KEY,
    site_name TEXT NOT NULL,
    site_url TEXT NOT NULL UNIQUE,
    username TEXT NOT NULL,
    encrypted_application_password TEXT NOT NULL,
    timezone TEXT NOT NULL,
    seo_guidelines TEXT NOT NULL DEFAULT '',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS articles (
    id UUID PRIMARY KEY,
    writer_id UUID NOT NULL REFERENCES users(id),
    wordpress_site_id UUID NOT NULL REFERENCES wordpress_sites(id),
    article_title TEXT NOT NULL,
    google_docs_url TEXT NOT NULL,
    primary_keyword TEXT NOT NULL,
    secondary_keywords JSONB NOT NULL DEFAULT '[]',
    seo_requirements JSONB NOT NULL DEFAULT '{}',
    categories JSONB NOT NULL DEFAULT '[]',
    tags JSONB NOT NULL DEFAULT '[]',
    publishing_type TEXT NOT NULL CHECK (publishing_type IN ('immediate', 'scheduled')),
    scheduled_at TIMESTAMPTZ,
    current_revision INTEGER NOT NULL DEFAULT 1,
    overall_status TEXT NOT NULL CHECK (
        overall_status IN (
            'submitted',
            'processing',
            'evaluation_completed',
            'revision_required',
            'approved',
            'publishing',
            'scheduled',
            'published',
            'failed'
        )
    ),
    failure_reason TEXT,
    drive_folder_id TEXT,
    post_slug TEXT,
    wordpress_post_id TEXT,
    wordpress_post_url TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS article_revisions (
    id UUID PRIMARY KEY,
    article_id UUID NOT NULL REFERENCES articles(id),
    revision_number INTEGER NOT NULL,
    processed_html TEXT,
    word_count INTEGER,
    metrics JSONB,
    submitted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (article_id, revision_number)
);

CREATE TABLE IF NOT EXISTS article_assets (
    id UUID PRIMARY KEY,
    article_id UUID NOT NULL REFERENCES articles(id),
    filename TEXT NOT NULL,
    google_drive_file_id TEXT,
    wordpress_media_id TEXT,
    wordpress_media_url TEXT,
    is_featured BOOLEAN NOT NULL DEFAULT FALSE,
    upload_status TEXT NOT NULL DEFAULT 'pending',
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS one_featured_asset
ON article_assets (article_id)
WHERE is_featured;

CREATE TABLE IF NOT EXISTS evaluation_results (
    id UUID PRIMARY KEY,
    article_id UUID NOT NULL REFERENCES articles(id),
    revision_id UUID NOT NULL REFERENCES article_revisions(id),
    overall_score INTEGER,
    individual_category_scores JSONB,
    strengths JSONB,
    issues JSONB,
    suggestions JSONB,
    keyword_analysis TEXT,
    evaluation_summary TEXT,
    suggested_tags JSONB,
    tag_confidence TEXT,
    tag_reason TEXT,
    tag_decision TEXT,
    model_name TEXT,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS publishing_logs (
    id UUID PRIMARY KEY,
    article_id UUID NOT NULL REFERENCES articles(id),
    revision_id UUID REFERENCES article_revisions(id),
    wordpress_site_id UUID REFERENCES wordpress_sites(id),
    wordpress_post_id TEXT,
    publishing_status TEXT NOT NULL,
    api_response JSONB,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS email_logs (
    id UUID PRIMARY KEY,
    article_id UUID REFERENCES articles(id),
    recipient TEXT NOT NULL,
    notification_type TEXT NOT NULL,
    status TEXT NOT NULL,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS articles_writer_idx ON articles (writer_id);
CREATE INDEX IF NOT EXISTS articles_site_idx ON articles (wordpress_site_id);
