-- Remove non-US/Canada builders and international labs.
-- Migration 008: Focus on US and Canada only.

-- Remove international labs (CASCADE will remove their lab_members and lab_spinouts)
DELETE FROM labs WHERE slug IN ('cambridge-ai', 'eth-zurich-ai', 'tsinghua-ai');

-- Remove builders with non-US/Canada locations who are not at US/Canada universities
-- (International students at US schools are kept)
DELETE FROM builders
WHERE location IS NOT NULL AND btrim(location) <> ''
  AND location NOT ILIKE '%USA%'
  AND location NOT ILIKE '%United States%'
  AND location NOT ILIKE '%Canada%'
  AND location NOT IN (
    'Berkeley, CA', 'Cambridge, MA', 'Seattle, WA', 'Pittsburgh, PA',
    'San Diego', 'Atlanta, GA', 'Stanford, CA', 'Pittsburgh',
    'Ann Arbor, MI', 'San Diego, CA', 'Seattle', 'Atlanta, Georgia',
    'Cambridge', 'Ithaca, NY', 'Atlanta', 'Ann Arbor', 'Champaign, IL',
    'Berkeley, California', 'Princeton, NJ', 'New Haven', 'New Haven, CT',
    'New York', 'Stanford', 'Evanston, IL', 'Boston, MA', 'Los Angeles',
    'San Diego, California', 'Ann Arbor, MI, USA', 'Boston',
    'Ann Arbor, Michigan', 'Champaign, Illinois', 'Pittsburgh, PA, USA',
    'Ithaca, New York', 'Seattle, Washington', 'Cambridge, Massachusetts',
    'Berkeley', 'Princeton', 'Evanston', 'Boston, Massachusetts',
    'New York, NY', 'Los Angeles, CA', 'San Francisco', 'San Francisco, CA',
    'Chicago, IL', 'Chicago', 'Houston, TX', 'Dallas, TX',
    'Philadelphia, PA', 'Austin, TX', 'Austin', 'Palo Alto, CA',
    'Mountain View, CA', 'Menlo Park, CA', 'Redmond, WA', 'Boulder, CO',
    'Boulder', 'Durham, NC', 'Durham', 'Nashville, TN', 'Nashville',
    'Providence, RI', 'Providence', 'Hanover, NH', 'Hanover',
    'Blacksburg, VA', 'Blacksburg', 'Gainesville, FL', 'Gainesville',
    'Tucson, AZ', 'Tempe, AZ', 'Tempe', 'West Lafayette, IN',
    'West Lafayette', 'Irvine, CA', 'Irvine', 'St. Louis, MO', 'St. Louis',
    'Baltimore, MD', 'Baltimore', 'Stony Brook, NY'
  )
  AND (
    university IS NULL OR university NOT IN (
      'Massachusetts Institute of Technology', 'Arizona State University',
      'Stanford University', 'University of California, Berkeley',
      'Carnegie Mellon University', 'University of Southern California',
      'University of Washington', 'Georgia Institute of Technology',
      'University of Illinois Urbana-Champaign', 'University of Michigan',
      'University of California, San Diego', 'Cornell University',
      'New York University', 'University of Maryland', 'Harvard University',
      'Princeton University', 'University of Texas at Austin',
      'Northwestern University', 'University of Toronto',
      'Northeastern University', 'Yale University',
      'University of Pennsylvania', 'Columbia University',
      'Johns Hopkins University', 'University of Waterloo',
      'Purdue University', 'University of California, Los Angeles',
      'Brown University', 'Duke University', 'University of Chicago',
      'Georgetown University', 'Dartmouth College',
      'California Institute of Technology', 'Rice University',
      'University of Wisconsin-Madison', 'Boston University',
      'Virginia Tech', 'University of Florida', 'Vanderbilt University',
      'University of Colorado Boulder', 'Washington University in St. Louis',
      'Emory University', 'University of Pittsburgh', 'University of Calgary'
    )
  );
