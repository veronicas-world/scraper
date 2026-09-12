-- Normalize messy university values in the builders table.
-- Many entries came from raw GitHub bio fragments (lab names, department
-- abbreviations, bootcamp names) instead of canonical university names.
-- This migration maps known messy values to their canonical equivalents
-- and NULLs out values that are clearly not universities.

-- === Map to canonical names from our universities config ===

-- UC San Diego variants
UPDATE builders SET university = 'University of California, San Diego'
WHERE university IN ('uc san diego', 'university of california san diego', 'ucsd extension');

-- MIT variants (labs and departments)
UPDATE builders SET university = 'Massachusetts Institute of Technology'
WHERE university IN ('mit csail', 'mit eecs', 'csail (mit)');

-- Georgia Tech variants
UPDATE builders SET university = 'Georgia Institute of Technology'
WHERE university IN ('georgiatech', 'gatech', '@gatech | member @phpmyadmin');

-- CMU variants (LTI = Language Technologies Institute, ML Dept)
UPDATE builders SET university = 'Carnegie Mellon University'
WHERE university IN ('lti', 'machine learning department');

-- UC Berkeley variant (BAIR = Berkeley AI Research)
UPDATE builders SET university = 'University of California, Berkeley'
WHERE university IN ('bair');

-- University of Washington variant
UPDATE builders SET university = 'University of Washington'
WHERE university IN ('uw cse');

-- University of Wisconsin-Madison variant
UPDATE builders SET university = 'University of Wisconsin-Madison'
WHERE university IN ('uw-madison');

-- UIUC variants
UPDATE builders SET university = 'University of Illinois Urbana-Champaign'
WHERE university IN ('cs@uiuc', 'dassl uiuc');

-- Yale variant
UPDATE builders SET university = 'Yale University'
WHERE university IN ('yale psychology');

-- === Title-case normalization for real universities not in config ===

UPDATE builders SET university = 'University of Cambridge'
WHERE university IN (
    'the university of cambridge',
    'university of cambridge',
    'cambridge',
    'cambridge university',
    'cambridge uni',
    'cambridge university in rl/ml'
);

UPDATE builders SET university = 'University of Pittsburgh'
WHERE university IN ('the university of pittsburgh', 'university of pittsburgh', 'pitt');

UPDATE builders SET university = 'University of Calgary'
WHERE university IN ('the university of calgary');

UPDATE builders SET university = 'Emory University'
WHERE university IN ('emory', 'emory cs', 'emory university');

-- === Set clearly non-university values to NULL ===

UPDATE builders SET university = NULL
WHERE university IN (
    '1337',
    'heart',
    'learn academy',
    'epicodus',
    'ada developers academy',
    'ada developers academy (c17)',
    'digital crafts',
    'digitalcrafts coding school in atlanta',
    'codefellows',
    'code fellows',
    'awesome inc',
    'bellevue college! majoring in data analysis : data management',
    'ads - fatec and passionate about technology',
    'cs',
    'cse',
    'ece',
    'eecs',
    'eecs department',
    'csa',
    'brain & cognitive sciences',
    'college of engineering',
    'department of electrical and computer engineering',
    'baker lab & gaurav lab',
    'eaps',
    '42',
    '42 lyon',
    '42 porto',
    '42lisbon'
);
