-- Labs tracking system: top university research labs, their members, and spinout companies.
-- Migration 005: Create labs, lab_members, and lab_spinouts tables with seed data.

-- === Tables ===

CREATE TABLE IF NOT EXISTS labs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL,
    slug text UNIQUE NOT NULL,
    university text NOT NULL,
    department text,
    description text,
    website_url text,
    focus_areas text[] DEFAULT '{}',
    s2_affiliations text[] DEFAULT '{}',
    member_count integer DEFAULT 0,
    spinout_count integer DEFAULT 0,
    created_at timestamptz DEFAULT now(),
    updated_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS lab_members (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    lab_id uuid NOT NULL REFERENCES labs(id) ON DELETE CASCADE,
    builder_id uuid REFERENCES builders(id) ON DELETE SET NULL,
    name text NOT NULL,
    role text,
    start_year integer,
    end_year integer,
    is_current boolean DEFAULT true,
    s2_author_id text,
    source text DEFAULT 'semantic_scholar',
    created_at timestamptz DEFAULT now(),
    UNIQUE (lab_id, s2_author_id),
    UNIQUE (lab_id, builder_id)
);

CREATE TABLE IF NOT EXISTS lab_spinouts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    lab_id uuid NOT NULL REFERENCES labs(id) ON DELETE CASCADE,
    name text NOT NULL,
    description text,
    year_founded integer,
    founders text[] DEFAULT '{}',
    yc_batch text,
    funding_stage text,
    website_url text,
    created_at timestamptz DEFAULT now()
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_lab_members_lab ON lab_members(lab_id);
CREATE INDEX IF NOT EXISTS idx_lab_members_builder ON lab_members(builder_id);
CREATE INDEX IF NOT EXISTS idx_lab_spinouts_lab ON lab_spinouts(lab_id);
CREATE INDEX IF NOT EXISTS idx_labs_university ON labs(university);

-- === Seed data: labs ===

INSERT INTO labs (name, slug, university, department, description, website_url, focus_areas, s2_affiliations) VALUES
-- MIT
('MIT CSAIL', 'mit-csail', 'Massachusetts Institute of Technology', 'Computer Science and Artificial Intelligence Laboratory', 'MIT''s largest research lab, with 100+ faculty and 700+ members spanning AI, robotics, systems, and theory. Birthplace of RSA, Akamai, iRobot, and Boston Dynamics.', 'https://www.csail.mit.edu/', '{"AI/ML","robotics","NLP","vision","systems","theory"}', '{"MIT CSAIL","CSAIL","Computer Science and Artificial Intelligence Laboratory"}'),
('MIT-IBM Watson AI Lab', 'mit-ibm-watson-ai-lab', 'Massachusetts Institute of Technology', 'MIT-IBM Watson AI Lab', 'Joint MIT-IBM research lab advancing AI through fundamental research and real-world applications.', 'https://mitibmwatsonailab.mit.edu/', '{"AI/ML","deep learning","NLP","vision"}', '{"MIT-IBM Watson AI Lab","MIT IBM Watson"}'),
('MIT Robotics', 'mit-robotics', 'Massachusetts Institute of Technology', 'Department of Electrical Engineering and Computer Science', 'MIT''s robotics research spanning manipulation, locomotion, autonomous systems, and human-robot interaction.', 'https://robotics.mit.edu/', '{"robotics","manipulation","locomotion","autonomous systems"}', '{"MIT Robotics","MIT Robot","MIT Locomotion"}'),
-- Stanford
('Stanford SAIL', 'stanford-sail', 'Stanford University', 'Stanford Artificial Intelligence Laboratory', 'Stanford''s primary AI research lab, founded in 1962. Research spans ML, NLP, vision, robotics, and AI safety.', 'https://ai.stanford.edu/', '{"AI/ML","NLP","vision","robotics","AI safety"}', '{"Stanford AI Lab","Stanford SAIL","Stanford Artificial Intelligence Laboratory"}'),
('Stanford NLP Group', 'stanford-nlp', 'Stanford University', 'Department of Computer Science', 'Leading NLP research group known for Stanford CoreNLP, GloVe embeddings, and foundation model research.', 'https://nlp.stanford.edu/', '{"NLP","deep learning","LLMs"}', '{"Stanford NLP","Stanford Natural Language Processing"}'),
('Stanford CRFM', 'stanford-crfm', 'Stanford University', 'Center for Research on Foundation Models', 'Stanford''s center for foundation model research, covering capabilities, ethics, and societal impact of large AI models.', 'https://crfm.stanford.edu/', '{"AI/ML","LLMs","foundation models","AI safety"}', '{"Stanford CRFM","Stanford Center for Research on Foundation Models","Stanford HAI"}'),
('Stanford Vision Lab', 'stanford-vision', 'Stanford University', 'Department of Computer Science', 'Computer vision research covering image understanding, scene parsing, and visual reasoning.', 'https://vision.stanford.edu/', '{"vision","deep learning","multimodal"}', '{"Stanford Vision","Stanford Vision Lab"}'),
('Stanford Robotics', 'stanford-robotics', 'Stanford University', 'Department of Computer Science', 'Robotics research spanning manipulation, autonomous driving, motion planning, and human-robot interaction.', 'https://robotics.stanford.edu/', '{"robotics","manipulation","autonomous driving","motion planning"}', '{"Stanford Robotics","Stanford Robot"}'),
-- Berkeley
('Berkeley BAIR', 'berkeley-bair', 'University of California, Berkeley', 'Berkeley Artificial Intelligence Research', 'Interdisciplinary AI research lab with 50+ faculty and 300+ grad students. Known for deep RL, robot learning, and foundation models.', 'https://bair.berkeley.edu/', '{"AI/ML","robotics","NLP","vision","reinforcement learning"}', '{"BAIR","Berkeley AI Research","BAIR Berkeley"}'),
('Berkeley RISELab', 'berkeley-riselab', 'University of California, Berkeley', 'Real-time Intelligent Secure Execution Lab', 'Research on real-time intelligent systems, building systems that can act with latency-bounded guarantees on cloud infrastructure.', 'https://rise.cs.berkeley.edu/', '{"systems","AI/ML","security","cloud"}', '{"RISELab","Berkeley RISELab","Berkeley RISE"}'),
('Berkeley Sky Computing', 'berkeley-sky-computing', 'University of California, Berkeley', 'Sky Computing Lab', 'Research on the future of cloud computing, building inter-cloud architectures that span multiple cloud providers.', 'https://sky.cs.berkeley.edu/', '{"systems","cloud","distributed systems"}', '{"Sky Computing","Berkeley Sky"}'),
('Berkeley Robotics', 'berkeley-robotics', 'University of California, Berkeley', 'Department of Electrical Engineering and Computer Sciences', 'Berkeley''s robotics research covering manipulation, motion planning, computer vision for robotics, and human-robot interaction.', 'https://robotics.eecs.berkeley.edu/', '{"robotics","manipulation","motion planning","human-robot interaction"}', '{"Berkeley Robotics","Berkeley Robot","AUTOLAB Berkeley"}'),
-- CMU
('CMU LTI', 'cmu-lti', 'Carnegie Mellon University', 'Language Technologies Institute', 'One of the world''s premier NLP and language technology research groups, spanning speech, translation, and LLM research.', 'https://www.lti.cs.cmu.edu/', '{"NLP","LLMs","speech","AI/ML"}', '{"CMU LTI","Carnegie Mellon Language Technologies","Language Technologies Institute"}'),
('CMU Robotics Institute', 'cmu-robotics-institute', 'Carnegie Mellon University', 'Robotics Institute', 'World''s largest university robotics research group, spanning autonomous vehicles, manipulation, perception, and human-robot interaction.', 'https://www.ri.cmu.edu/', '{"robotics","autonomous systems","perception","manipulation"}', '{"CMU Robotics Institute","Carnegie Mellon Robotics"}'),
('CMU Machine Learning Department', 'cmu-ml-dept', 'Carnegie Mellon University', 'Machine Learning Department', 'The world''s first Machine Learning department, founded by Tom Mitchell. Fundamental and applied ML research.', 'https://www.cs.cmu.edu/ML', '{"AI/ML","deep learning","theory","reinforcement learning"}', '{"CMU Machine Learning","Carnegie Mellon Machine Learning"}'),
('CMU HCI Institute', 'cmu-hci', 'Carnegie Mellon University', 'Human-Computer Interaction Institute', 'Interdisciplinary research in human-computer interaction, spanning UX, accessibility, AI interfaces, and learning technologies.', 'https://hcii.cmu.edu/', '{"HCI","AI/ML","accessibility","learning sciences"}', '{"CMU HCI","Carnegie Mellon Human-Computer Interaction"}'),
-- Other top labs
('Princeton NLP', 'princeton-nlp', 'Princeton University', 'Natural Language Processing Group', 'NLP research at Princeton, known for work on language understanding, reasoning, and LLM capabilities.', 'https://nlp.cs.princeton.edu/', '{"NLP","LLMs","reasoning"}', '{"Princeton NLP","Princeton Natural Language Processing"}'),
('Cornell Tech', 'cornell-tech', 'Cornell University', 'Cornell Tech Campus', 'Cornell''s NYC tech campus, with research spanning AI, NLP, vision, and human-computer interaction.', 'https://tech.cornell.edu/', '{"AI/ML","NLP","vision","HCI"}', '{"Cornell Tech","Cornell NYC"}'),
('Georgia Tech IRIM', 'georgia-tech-irim', 'Georgia Institute of Technology', 'Institute for Robotics and Intelligent Machines', 'Interdisciplinary robotics institute spanning 7 departments, with research in perception, control, manipulation, and autonomous systems.', 'https://robotics.gatech.edu/', '{"robotics","AI/ML","perception","control"}', '{"Georgia Tech IRIM","Georgia Tech Robotics"}'),
('UT Austin NLP', 'ut-austin-nlp', 'University of Texas at Austin', 'Natural Language Processing Group', 'NLP research at UT Austin, spanning language understanding, generation, and reasoning.', 'https://nlp.cs.utexas.edu/', '{"NLP","LLMs","reasoning"}', '{"UT Austin NLP","University of Texas NLP"}'),
('UW NLP', 'uw-nlp', 'University of Washington', 'NLP Group', 'NLP research at UW, known for AllenNLP, ELMo, and foundation model research.', 'https://nlp.washington.edu/', '{"NLP","LLMs","multilingual"}', '{"UW NLP","University of Washington NLP","AllenNLP"}'),
('UW Robotics', 'uw-robotics', 'University of Washington', 'Robotics and State Estimation Lab', 'Robotics research at UW, spanning perception, manipulation, and robot learning.', 'https://rse-lab.cs.washington.edu/', '{"robotics","perception","manipulation"}', '{"UW Robotics","University of Washington Robotics"}'),
('NYU CDS', 'nyu-cds', 'New York University', 'Center for Data Science', 'NYU''s Center for Data Science, home to Yann LeCun''s group and deep learning research.', 'https://cds.nyu.edu/', '{"AI/ML","deep learning","NLP","vision"}', '{"NYU CDS","NYU Center for Data Science","NYU Data Science"}'),
('USC ISI', 'usc-isi', 'University of Southern California', 'Information Sciences Institute', 'USC''s ISI, a major research unit spanning AI, NLP, robotics, and distributed systems.', 'https://www.isi.edu/', '{"AI/ML","NLP","robotics","systems"}', '{"USC ISI","USC Information Sciences Institute"}'),
('Caltech CMS', 'caltech-cms', 'California Institute of Technology', 'Computing and Mathematical Sciences', 'Caltech''s computing and mathematical sciences research, spanning AI, robotics, and optimization.', 'https://cms.caltech.edu/', '{"AI/ML","robotics","theory","optimization"}', '{"Caltech CMS","Caltech Computing"}'),
('University of Cambridge AI', 'cambridge-ai', 'University of Cambridge', 'Department of Computer Science and Technology', 'Cambridge''s computer science and AI research, one of the UK''s leading CS departments.', 'https://www.cst.cam.ac.uk/', '{"AI/ML","NLP","vision","systems"}', '{"Cambridge Computer Science","University of Cambridge AI"}'),
('ETH Zurich AI', 'eth-zurich-ai', 'ETH Zurich', 'Institute for Machine Learning', 'ETH Zurich''s AI and ML research, spanning deep learning, robotics, and computer vision.', 'https://ai.ethz.ch/', '{"AI/ML","deep learning","robotics","vision"}', '{"ETH Zurich","ETH AI","ETH Machine Learning"}'),
('Tsinghua AI', 'tsinghua-ai', 'Tsinghua University', 'Institute for Artificial Intelligence', 'Tsinghua''s AI research institute, one of China''s top AI programs.', 'https://ai.tsinghua.edu.cn/', '{"AI/ML","deep learning","NLP","vision"}', '{"Tsinghua University","Tsinghua AI"}'),
('Mila', 'mila', 'Université de Montréal', 'Montreal Institute for Learning Algorithms', 'Founded by Yoshua Bengio, Mila is the world''s largest academic deep learning research center with 1000+ researchers.', 'https://mila.quebec/', '{"AI/ML","deep learning","NLP","reinforcement learning"}', '{"Mila","Montreal Institute for Learning Algorithms"}')
ON CONFLICT (slug) DO NOTHING;

-- === Seed data: spinouts ===

INSERT INTO lab_spinouts (lab_id, name, description, year_founded, founders) VALUES
-- MIT CSAIL
((SELECT id FROM labs WHERE slug = 'mit-csail'), 'Boston Dynamics', 'Advanced mobile robots (Spot, Atlas)', 1992, '{"Marc Raibert"}'),
((SELECT id FROM labs WHERE slug = 'mit-csail'), 'iRobot', 'Consumer and defense robots (Roomba)', 1990, '{"Rodney Brooks","Colin Angle","Helen Greiner"}'),
((SELECT id FROM labs WHERE slug = 'mit-csail'), 'Akamai', 'Content delivery network serving 30% of web traffic', 1998, '{"Danny Lewin","Tom Leighton"}'),
((SELECT id FROM labs WHERE slug = 'mit-csail'), 'Meraki', 'Cloud-controlled networking (acquired by Cisco)', 2006, '{"Sanjit Biswas","John Bicket","Hans Robertson"}'),
((SELECT id FROM labs WHERE slug = 'mit-csail'), 'Dropbox', 'Cloud storage and collaboration', 2007, '{"Drew Houston"}'),
((SELECT id FROM labs WHERE slug = 'mit-csail'), 'RSA Security', 'Public-key cryptography', 1982, '{"Ron Rivest","Adi Shamir","Leonard Adleman"}'),
-- Stanford SAIL
((SELECT id FROM labs WHERE slug = 'stanford-sail'), 'Google', 'Search and AI (PageRank developed at Stanford)', 1998, '{"Larry Page","Sergey Brin"}'),
((SELECT id FROM labs WHERE slug = 'stanford-sail'), 'Coursera', 'Online education platform', 2012, '{"Andrew Ng","Daphne Koller"}'),
((SELECT id FROM labs WHERE slug = 'stanford-sail'), 'Snorkel AI', 'Programmatic data labeling for ML', 2019, '{"Alex Ratner","Stephen Bach","Chris Ré"}'),
-- Stanford NLP
((SELECT id FROM labs WHERE slug = 'stanford-nlp'), 'Snorkel AI', 'Programmatic data labeling for ML', 2019, '{"Alex Ratner","Stephen Bach","Chris Ré"}'),
-- Berkeley BAIR
((SELECT id FROM labs WHERE slug = 'berkeley-bair'), 'Physical Intelligence', 'Foundation models for robotics manipulation', 2024, '{"Karol Hausman","Sergey Levine","Chelsea Finn"}'),
((SELECT id FROM labs WHERE slug = 'berkeley-bair'), 'Covariant', 'AI-powered robotic manipulation for warehouses', 2017, '{"Pieter Abbeel","Peter Chen","Rocky Duan","Tianhao Zhang"}'),
((SELECT id FROM labs WHERE slug = 'berkeley-bair'), 'Ambi Robotics', 'AI-powered parcel sorting robots', 2020, '{"Jeff Mahler","Ken Goldberg"}'),
((SELECT id FROM labs WHERE slug = 'berkeley-bair'), 'Safe AI', 'AI safety and autonomous vehicle systems', 2017, '{"Anca Dragan"}'),
-- CMU Robotics Institute
((SELECT id FROM labs WHERE slug = 'cmu-robotics-institute'), 'NREC', 'National Robotics Engineering Center (commercial robotics)', 1995, '{}')
ON CONFLICT DO NOTHING;

-- Update spinout counts
UPDATE labs SET spinout_count = (
    SELECT count(*) FROM lab_spinouts WHERE lab_spinouts.lab_id = labs.id
);

-- === RLS Policies ===

ALTER TABLE labs ENABLE ROW LEVEL SECURITY;
ALTER TABLE lab_members ENABLE ROW LEVEL SECURITY;
ALTER TABLE lab_spinouts ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Public read access for labs" ON labs;
CREATE POLICY "Public read access for labs" ON labs
    FOR SELECT USING (true);

DROP POLICY IF EXISTS "Anon insert for labs" ON labs;
CREATE POLICY "Anon insert for labs" ON labs
    FOR INSERT WITH CHECK (true);

DROP POLICY IF EXISTS "Anon update for labs" ON labs;
CREATE POLICY "Anon update for labs" ON labs
    FOR UPDATE USING (true);

DROP POLICY IF EXISTS "Public read access for lab_members" ON lab_members;
CREATE POLICY "Public read access for lab_members" ON lab_members
    FOR SELECT USING (true);

DROP POLICY IF EXISTS "Anon insert for lab_members" ON lab_members;
CREATE POLICY "Anon insert for lab_members" ON lab_members
    FOR INSERT WITH CHECK (true);

DROP POLICY IF EXISTS "Anon update for lab_members" ON lab_members;
CREATE POLICY "Anon update for lab_members" ON lab_members
    FOR UPDATE USING (true);

DROP POLICY IF EXISTS "Public read access for lab_spinouts" ON lab_spinouts;
CREATE POLICY "Public read access for lab_spinouts" ON lab_spinouts
    FOR SELECT USING (true);

DROP POLICY IF EXISTS "Anon insert for lab_spinouts" ON lab_spinouts;
CREATE POLICY "Anon insert for lab_spinouts" ON lab_spinouts
    FOR INSERT WITH CHECK (true);

DROP POLICY IF EXISTS "Anon update for lab_spinouts" ON lab_spinouts;
CREATE POLICY "Anon update for lab_spinouts" ON lab_spinouts
    FOR UPDATE USING (true);

-- === Aggregate helpers ===

CREATE OR REPLACE FUNCTION get_labs_overview()
RETURNS TABLE (
    id uuid,
    name text,
    slug text,
    university text,
    description text,
    website_url text,
    focus_areas text[],
    member_count integer,
    spinout_count integer
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        l.id,
        l.name,
        l.slug,
        l.university,
        l.description,
        l.website_url,
        l.focus_areas,
        count(DISTINCT lm.id)::integer AS member_count,
        l.spinout_count
    FROM labs l
    LEFT JOIN lab_members lm ON lm.lab_id = l.id
    GROUP BY l.id, l.name, l.slug, l.university, l.description, l.website_url, l.focus_areas, l.spinout_count
    ORDER BY l.spinout_count DESC, count(DISTINCT lm.id) DESC, l.name;
$$;

GRANT EXECUTE ON FUNCTION get_labs_overview() TO anon;
