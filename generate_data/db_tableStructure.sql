CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE problem_data (
    ticket_number VARCHAR(50) PRIMARY KEY,
    content TEXT,
    embedding VECTOR(1024),
    metadata JSONB,
    is_closed BOOLEAN DEFAULT TRUE
);

CREATE TABLE incident_data (
    ticket_number VARCHAR(50) PRIMARY KEY,
    content TEXT,
    embedding VECTOR(1024),
    metadata JSONB,
    is_closed BOOLEAN DEFAULT TRUE
);

CREATE INDEX problem_embedding_idx ON problem_data USING hnsw (embedding vector_cosine_ops);
CREATE INDEX incident_embedding_idx ON incident_data USING hnsw (embedding vector_cosine_ops);
