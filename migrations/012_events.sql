-- Events directory and structured team results.
-- Covers public hackathons, accelerator demo days, and lab/showcase events.

CREATE TABLE IF NOT EXISTS events (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    slug TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'hackathon'
        CHECK (kind IN ('hackathon', 'demo_day', 'showcase')),
    organizer TEXT,
    institution TEXT,
    description TEXT,
    event_date DATE,
    location TEXT,
    website_url TEXT,
    results_url TEXT,
    source_platform TEXT NOT NULL DEFAULT 'manual',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_events_kind ON events(kind);
CREATE INDEX IF NOT EXISTS idx_events_date ON events(event_date DESC);
CREATE INDEX IF NOT EXISTS idx_events_active ON events(is_active) WHERE is_active = TRUE;

CREATE TABLE IF NOT EXISTS event_results (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    event_id UUID NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    project_name TEXT NOT NULL,
    project_url TEXT,
    project_description TEXT,
    placement TEXT,
    prize TEXT,
    is_winner BOOLEAN NOT NULL DEFAULT FALSE,
    source_url TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(event_id, project_url)
);

CREATE INDEX IF NOT EXISTS idx_event_results_event ON event_results(event_id);
CREATE INDEX IF NOT EXISTS idx_event_results_winner
    ON event_results(is_winner) WHERE is_winner = TRUE;

CREATE TABLE IF NOT EXISTS event_result_builders (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    result_id UUID NOT NULL REFERENCES event_results(id) ON DELETE CASCADE,
    builder_id UUID NOT NULL REFERENCES builders(id) ON DELETE CASCADE,
    name_snapshot TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(result_id, builder_id)
);

CREATE INDEX IF NOT EXISTS idx_event_result_builders_result
    ON event_result_builders(result_id);
CREATE INDEX IF NOT EXISTS idx_event_result_builders_builder
    ON event_result_builders(builder_id);

-- Public dashboard reads and scraper writes use the existing anon role.
ALTER TABLE events ENABLE ROW LEVEL SECURITY;
ALTER TABLE event_results ENABLE ROW LEVEL SECURITY;
ALTER TABLE event_result_builders ENABLE ROW LEVEL SECURITY;

GRANT SELECT, INSERT, UPDATE ON events TO anon;
GRANT SELECT, INSERT, UPDATE ON event_results TO anon;
GRANT SELECT, INSERT, UPDATE ON event_result_builders TO anon;

DROP POLICY IF EXISTS "Public read access for events" ON events;
CREATE POLICY "Public read access for events" ON events
    FOR SELECT USING (true);
DROP POLICY IF EXISTS "Anon write access for events" ON events;
CREATE POLICY "Anon write access for events" ON events
    FOR INSERT WITH CHECK (true);
CREATE POLICY "Anon update access for events" ON events
    FOR UPDATE USING (true);

DROP POLICY IF EXISTS "Public read access for event_results" ON event_results;
CREATE POLICY "Public read access for event_results" ON event_results
    FOR SELECT USING (true);
DROP POLICY IF EXISTS "Anon write access for event_results" ON event_results;
CREATE POLICY "Anon write access for event_results" ON event_results
    FOR INSERT WITH CHECK (true);
CREATE POLICY "Anon update access for event_results" ON event_results
    FOR UPDATE USING (true);

DROP POLICY IF EXISTS "Public read access for event_result_builders"
    ON event_result_builders;
CREATE POLICY "Public read access for event_result_builders"
    ON event_result_builders FOR SELECT USING (true);
DROP POLICY IF EXISTS "Anon write access for event_result_builders"
    ON event_result_builders;
CREATE POLICY "Anon write access for event_result_builders"
    ON event_result_builders FOR INSERT WITH CHECK (true);
CREATE POLICY "Anon update access for event_result_builders"
    ON event_result_builders FOR UPDATE USING (true);

-- Seed the current public event catalog. Results are populated by the scraper
-- when a project source_event matches one of these names.
INSERT INTO events (
    slug, name, kind, organizer, institution, description,
    website_url, results_url, source_platform
)
VALUES
    ('treehacks-2025', 'TreeHacks 2025', 'hackathon', 'TreeHacks', 'Stanford University', 'Stanford collegiate hackathon.', 'https://treehacks-2025.devpost.com', 'https://treehacks-2025.devpost.com/project-gallery', 'devpost'),
    ('cal-hacks-6', 'Cal Hacks 6.0', 'hackathon', 'Cal Hacks', 'UC Berkeley', 'UC Berkeley collegiate hackathon.', 'https://cal-hacks-6.devpost.com', 'https://cal-hacks-6.devpost.com/project-gallery', 'devpost'),
    ('hackharvard-2025', 'HackHarvard 2025', 'hackathon', 'HackHarvard', 'Harvard University', 'Harvard student hackathon.', 'https://hackharvard-2025.devpost.com', 'https://hackharvard-2025.devpost.com/project-gallery', 'devpost'),
    ('mhacks-2025', 'MHacks 2025', 'hackathon', 'MHacks', 'University of Michigan', 'University of Michigan student hackathon.', 'https://mhacks-2025.devpost.com', 'https://mhacks-2025.devpost.com/project-gallery', 'devpost'),
    ('hackillinois-2025', 'HackIllinois 2025', 'hackathon', 'HackIllinois', 'University of Illinois Urbana-Champaign', 'University of Illinois collegiate hackathon.', 'https://hackillinois-2025.devpost.com', 'https://hackillinois-2025.devpost.com/project-gallery', 'devpost'),
    ('hackutd-2025', 'HackUTD 2025', 'hackathon', 'HackUTD', 'UT Dallas', 'University of Texas at Dallas collegiate hackathon.', 'https://hackutd-2025.devpost.com', 'https://hackutd-2025.devpost.com/project-gallery', 'devpost'),
    ('hackncstate-2025', 'HackNCState 2025', 'hackathon', 'HackNCState', 'NC State University', 'North Carolina student hackathon open to participants from across the state and country.', 'https://hackncstate2025.devpost.com', 'https://hackncstate2025.devpost.com/project-gallery', 'devpost'),
    ('mit-reality-hack-2025', 'MIT Reality Hack 2025', 'hackathon', 'MIT Reality Hack', 'MIT', 'MIT-centered reality and immersive technology hackathon.', 'https://mit-reality-hack-2025.devpost.com', 'https://mit-reality-hack-2025.devpost.com/project-gallery', 'devpost'),
    ('sunhacks-2025', 'SunHacks 2025', 'hackathon', 'SunHacks', 'Arizona State University', 'Arizona State University hackathon.', 'https://sunhacks2025.devpost.com', 'https://sunhacks2025.devpost.com/project-gallery', 'devpost'),
    ('hoohacks', 'HooHacks', 'hackathon', 'HooHacks', 'University of Virginia', 'University of Virginia student hackathon.', 'https://hoohacks.devpost.com', 'https://hoohacks.devpost.com/project-gallery', 'devpost'),
    ('hack-the-north-2025', 'Hack the North 2025', 'hackathon', 'Hack the North', 'University of Waterloo', 'Canada-wide collegiate hackathon.', 'https://hackthenorth2025.devpost.com', 'https://hackthenorth2025.devpost.com/project-gallery', 'devpost'),
    ('qhacks-2025', 'QHacks 2025', 'hackathon', 'QHacks', 'Queen''s University', 'Queen''s University annual hackathon.', 'https://qhacks-2025.devpost.com', 'https://qhacks-2025.devpost.com/project-gallery', 'devpost'),
    ('makeuoft-2025', 'MakeUofT 2025', 'hackathon', 'MakeUofT', 'University of Toronto', 'Canada''s hardware-focused university hackathon.', 'https://makeuoft-2025.devpost.com', 'https://makeuoft-2025.devpost.com/project-gallery', 'devpost'),
    ('cmd-f-2025', 'cmd-f 2025', 'hackathon', 'cmd-f', 'Canada', 'Canadian hackathon celebrating underrepresented genders in tech.', 'https://cmd-f-2025.devpost.com', 'https://cmd-f-2025.devpost.com/project-gallery', 'devpost'),
    ('genai-genesis-2025', 'GenAI Genesis 2025', 'hackathon', 'GenAI Genesis', 'Canada', 'Canada-wide generative AI hackathon.', 'https://genai-genesis-2025.devpost.com', 'https://genai-genesis-2025.devpost.com/project-gallery', 'devpost'),
    ('nwhacks-2025', 'nwHacks 2025', 'hackathon', 'nwHacks', 'University of British Columbia', 'Western Canada collegiate hackathon.', 'https://nwhacks-2025.devpost.com', 'https://nwhacks-2025.devpost.com/project-gallery', 'devpost'),
    ('microsoft-generative-ai', 'Microsoft Generative AI Hackathon', 'hackathon', 'Microsoft', 'Microsoft', 'Public company-hosted generative AI hackathon.', 'https://microsoftgenai.devpost.com', 'https://microsoftgenai.devpost.com/project-gallery', 'devpost'),
    ('code-without-barriers', 'Code; Without Barriers', 'hackathon', 'Microsoft', 'Microsoft', 'Public Microsoft data and AI hackathon.', 'https://codewithoutbarriers.devpost.com', 'https://codewithoutbarriers.devpost.com/project-gallery', 'devpost'),
    ('google-ai-hackathon', 'Google AI Hackathon', 'hackathon', 'Google', 'Google', 'Public generative AI hackathon.', 'https://googleai.devpost.com', 'https://googleai.devpost.com/project-gallery', 'devpost'),
    ('google-developer-hackathon', 'Google Developer Hackathon', 'hackathon', 'Google', 'Google', 'Public Google developer hackathon.', 'https://google-developer-hackathon.devpost.com', 'https://google-developer-hackathon.devpost.com/project-gallery', 'devpost'),
    ('developerweek-ai-ml-2025', 'DeveloperWeek AI + ML Hackathon 2025', 'hackathon', 'DeveloperWeek', 'DeveloperWeek', 'AI and machine learning hackathon at DeveloperWeek.', 'https://developerweek-ai2025-hackathon.devpost.com', 'https://developerweek-ai2025-hackathon.devpost.com/project-gallery', 'devpost'),
    ('worlds-largest-hackathon', 'World''s Largest Hackathon', 'hackathon', 'Bolt', 'Bolt', 'Company-hosted public AI hackathon.', 'https://worldslargesthackathon.devpost.com', 'https://worldslargesthackathon.devpost.com/project-gallery', 'devpost'),
    ('openai-open-model-2025', 'OpenAI Open Model Hackathon', 'hackathon', 'OpenAI', 'OpenAI', 'Public open model hackathon.', 'https://openai2025.devpost.com', 'https://openai2025.devpost.com/project-gallery', 'devpost'),
    ('elevenlabs-a16z-worldwide', 'ElevenLabs x a16z Worldwide Hackathon', 'hackathon', 'ElevenLabs and a16z', 'ElevenLabs / Andreessen Horowitz', 'VC-backed worldwide AI agents hackathon.', 'https://elevenlabs-worldwide-hackathon.devpost.com', 'https://elevenlabs-worldwide-hackathon.devpost.com/project-gallery', 'devpost'),
    ('a16z-battle-of-the-hacks-4', 'a16z Battle of the Hacks 4.0', 'hackathon', 'Andreessen Horowitz', 'Andreessen Horowitz', 'VC-backed competition among university hackathon organizers.', 'https://battleofthehacks4.devpost.com', 'https://battleofthehacks4.devpost.com/project-gallery', 'devpost'),
    ('hacksc-lovable-a16z-2025', 'HackSC x Lovable x a16z', 'hackathon', 'HackSC, Lovable, and a16z', 'USC / Andreessen Horowitz', 'VC-backed student and builder hackathon.', 'https://hacksc-x-lovable-2025-.devpost.com', 'https://hacksc-x-lovable-2025-.devpost.com/project-gallery', 'devpost'),
    ('yc-demo-day', 'Y Combinator Demo Day', 'demo_day', 'Y Combinator', 'Y Combinator', 'Accelerator demo day. Public coverage varies by batch and investor access.', 'https://www.ycombinator.com/demoday', 'https://www.ycombinator.com/companies', 'official'),
    ('stanford-venture-studio-demo-day', 'Stanford Venture Studio Demo Day', 'demo_day', 'Stanford Venture Studio', 'Stanford University', 'Student startup pitches from Stanford Venture Studio.', 'https://www.gsb.stanford.edu/experience/news-history/stanford-venture-studio-demo-day', 'https://www.gsb.stanford.edu/experience/news-history/stanford-venture-studio-demo-day', 'official'),
    ('stanford-founders-demo-day', 'Stanford Founders Demo Day', 'demo_day', 'Stanford Founders', 'Stanford University', 'Graduate founder demo day with Stanford-affiliated startups.', 'https://stanfordfounders.stanford.edu', 'https://stanfordfounders.stanford.edu', 'official'),
    ('princeton-elab-demo-day', 'Princeton eLab Demo Day', 'demo_day', 'Keller Center', 'Princeton University', 'Student venture showcase from the eLab accelerator.', 'https://kellercenter.princeton.edu', 'https://kellercenter.princeton.edu', 'official'),
    ('stanford-accelerator-learning-demo-day', 'Stanford Accelerator for Learning Demo Day', 'demo_day', 'Stanford Accelerator for Learning', 'Stanford University', 'Student and recent alumni education technology demo day.', 'https://acceleratelearning.stanford.edu/event/student-and-alumni-demo-day/', 'https://acceleratelearning.stanford.edu/event/student-and-alumni-demo-day/', 'official'),
    ('harvardae-accelerator-demo-day', 'HarvardAE Accelerator Demo Day', 'demo_day', 'Harvard Alumni Entrepreneurs', 'Harvard University', 'Accelerator founder demo day.', 'https://www.harvardae.org/events-overview/2025/hae-accelerator-demo-day-2025', 'https://www.harvardae.org/events-overview/2025/hae-accelerator-demo-day-2025', 'official'),
    ('mit-media-lab-demo-day', 'MIT Media Lab Demo Day', 'demo_day', 'MIT Media Lab', 'MIT', 'Student and research venture showcase from the MIT Media Lab.', 'https://www.media.mit.edu', 'https://www.media.mit.edu', 'official'),
    ('cmu-robotics-showcase', 'CMU Robotics Showcase and Demo Day', 'showcase', 'Carnegie Mellon Robotics', 'Carnegie Mellon University', 'Robotics research and student project showcase.', 'https://www.cmu.edu/robotics', 'https://www.cmu.edu/news', 'official'),
    ('stanford-student-robotics-showcase', 'Stanford Student Robotics Showcase', 'showcase', 'Stanford Student Robotics', 'Stanford University', 'Student-built robotics projects and team showcase.', 'https://stanfordssr.org', 'https://stanfordssr.org', 'official')
ON CONFLICT (slug) DO UPDATE SET
    name = EXCLUDED.name,
    kind = EXCLUDED.kind,
    organizer = EXCLUDED.organizer,
    institution = EXCLUDED.institution,
    description = EXCLUDED.description,
    website_url = EXCLUDED.website_url,
    results_url = EXCLUDED.results_url,
    source_platform = EXCLUDED.source_platform,
    updated_at = NOW();

-- Event overview for the Discover page.
CREATE OR REPLACE FUNCTION get_events_overview()
RETURNS TABLE (
    id UUID,
    slug TEXT,
    name TEXT,
    kind TEXT,
    organizer TEXT,
    institution TEXT,
    description TEXT,
    event_date DATE,
    location TEXT,
    website_url TEXT,
    results_url TEXT,
    source_platform TEXT,
    result_count BIGINT,
    builder_count BIGINT
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        e.id,
        e.slug,
        e.name,
        e.kind,
        e.organizer,
        e.institution,
        e.description,
        e.event_date,
        e.location,
        e.website_url,
        e.results_url,
        e.source_platform,
        COUNT(DISTINCT r.id)::BIGINT AS result_count,
        COUNT(DISTINCT rb.builder_id)::BIGINT AS builder_count
    FROM events e
    LEFT JOIN event_results r ON r.event_id = e.id
    LEFT JOIN event_result_builders rb ON rb.result_id = r.id
    WHERE e.is_active = TRUE
    GROUP BY e.id
    ORDER BY e.event_date DESC NULLS LAST, e.name;
$$;

GRANT EXECUTE ON FUNCTION get_events_overview() TO anon;

-- Flatten event teams and builders for the event detail page.
CREATE OR REPLACE FUNCTION get_event_results(event_slug TEXT)
RETURNS TABLE (
    result_id UUID,
    event_id UUID,
    project_name TEXT,
    project_url TEXT,
    project_description TEXT,
    placement TEXT,
    prize TEXT,
    is_winner BOOLEAN,
    source_url TEXT,
    builder_id UUID,
    builder_name TEXT,
    github_username TEXT,
    builder_score FLOAT,
    university TEXT,
    student_confidence FLOAT
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        r.id,
        r.event_id,
        r.project_name,
        r.project_url,
        r.project_description,
        r.placement,
        r.prize,
        r.is_winner,
        r.source_url,
        rb.builder_id,
        COALESCE(b.name, rb.name_snapshot),
        b.github_username,
        b.builder_score,
        b.university,
        b.student_confidence
    FROM events e
    JOIN event_results r ON r.event_id = e.id
    LEFT JOIN event_result_builders rb ON rb.result_id = r.id
    LEFT JOIN builders b ON b.id = rb.builder_id
    WHERE e.slug = event_slug
    ORDER BY r.is_winner DESC, r.placement NULLS LAST,
        b.builder_score DESC NULLS LAST, r.project_name;
$$;

GRANT EXECUTE ON FUNCTION get_event_results(TEXT) TO anon;
