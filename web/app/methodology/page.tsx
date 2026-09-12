import { PageHead, Panel } from "@/components/ui";

const components = [
  {
    name: "GitHub activity",
    weight: "25%",
    description: "Sustained, recent building activity.",
    details: "Commits in the last 90 days, repository count, followers, and a recent-activity bonus.",
  },
  {
    name: "Project quality",
    weight: "15%",
    description: "Evidence that projects are useful and complete.",
    details: "Repository stars and forks, README presence and depth, descriptions, and an originality proxy.",
  },
  {
    name: "Hackathon performance",
    weight: "10%",
    description: "Shipping and competing in time-bounded projects.",
    details: "Participation, wins, and a one-time bonus for grand-prize, best-in-show, or first-place results.",
  },
  {
    name: "Tech-stack relevance",
    weight: "15%",
    description: "Fit with the technical areas we are currently scouting.",
    details: "Matches against configured Guild and investment stacks, including Python, TypeScript, AI/ML, Rust, and Go.",
  },
  {
    name: "Student verification",
    weight: "15%",
    description: "Confidence that a profile is a current or recent student.",
    details: "Student-language in a bio, a known university email domain, university-location proximity, explicit university affiliation, and GitHub company data.",
  },
  {
    name: "Online presence",
    weight: "15%",
    description: "Whether a builder leaves useful, connected evidence across the web.",
    details: "Websites, Twitter, LinkedIn, multiple source platforms, public repositories, research, and manual prospecting.",
  },
  {
    name: "Network signals",
    weight: "5%",
    description: "Signals that a builder works with or is connected to others.",
    details: "Multiple discovery sources and team projects with more than one member.",
  },
];

const sources = [
  {
    name: "GitHub",
    role: "Code, commits, repositories, stars, forks, languages, topics, followers, and profile metadata.",
  },
  {
    name: "arXiv",
    role: "Research authorship and paper discovery, especially for graduate students and research-oriented builders.",
  },
  {
    name: "Semantic Scholar",
    role: "Author affiliations, lab rosters, paper metadata, citation counts, influential citations, and fields of study.",
  },
  {
    name: "Public hackathon galleries",
    role: "Winner-marked projects from public Devpost galleries hosted by companies, VC-backed programs, universities, and Canada-wide events.",
  },
  {
    name: "Lab rosters",
    role: "Public research-lab affiliation searches used to find builders connected to tracked US and Canadian labs.",
  },
  {
    name: "Manual curation",
    role: "User-added profiles and notes. Manual review is an explicit signal, not a claim that the profile is objectively better.",
  },
];

const references = [
  {
    title: "Understanding Skills for OSS Communities on GitHub",
    citation: "Jenny T. Liang, University of Washington, 2022",
    href: "https://arxiv.org/abs/2209.02222",
    note: "Studies how skills can be represented and inferred from open-source activity. It supports using repositories, languages, and contribution patterns as observable evidence, while not treating them as a complete measure of ability.",
  },
  {
    title: "What Makes a Good Developer? An Empirical Study of Developers’ Technical and Social Skills",
    citation: "Vipul Sapra et al., IEEE, 2018",
    href: "https://ieeexplore.ieee.org/document/8506577/",
    note: "Finds that collaboration is a frequently identified competency category and examines signals from online developer communities. This informs our inclusion of team and network evidence alongside technical activity.",
  },
  {
    title: "Using GitHub in Large Software Engineering Classes: An Exploratory Case Study",
    citation: "Miroslav Tushev, Grant Williams, and Anas Mahmoud, 2020",
    href: "https://www.tandfonline.com/doi/abs/10.1080/08993408.2019.1696168",
    note: "Shows how GitHub activity and collaboration can be used to understand student project work. It is educational research, not a hiring or investment formula, so we use it as adjacent evidence rather than a direct recipe.",
  },
  {
    title: "Harmonic",
    citation: "Public product description and industry precedent",
    href: "https://harmonic.ai/",
    note: "The dashboard is inspired by the general idea of a continuously refreshed, multi-source talent graph. Harmonic’s public materials describe the product at a high level; they do not publish the private ranking formula used here.",
  },
];

export default function MethodologyPage() {
  return (
    <div>
      <PageHead
        eyebrow="About the system"
        title="Builder scoring methodology"
        description="A transparent prioritization system for finding promising student builders across public technical, research, and collaboration signals."
      />

      <div className="flex flex-col" style={{ gap: "24px" }}>
        <Panel title="The short version" meta="0–100 score">
          <div className="grid gap-6 md:grid-cols-[1.2fr_0.8fr]">
            <div>
              <p
                style={{
                  fontSize: "20px",
                  lineHeight: 1.4,
                  margin: 0,
                  maxWidth: "680px",
                }}
              >
                We combine evidence of building, research, student status,
                technical fit, and collaboration into one review queue.
              </p>
              <p
                style={{
                  color: "var(--sepia)",
                  fontSize: "14px",
                  lineHeight: 1.65,
                  margin: "14px 0 0",
                  maxWidth: "680px",
                }}
              >
                The score helps a human decide where to look first. It is not a
                measure of a person&apos;s worth, a hiring decision, or an
                investment recommendation. Profiles should be reviewed with
                their underlying evidence, context, and recency.
              </p>
            </div>
            <div
              style={{
                borderLeft: "1px solid var(--line)",
                paddingLeft: "20px",
              }}
            >
              <p className="eyebrow">Design principles</p>
              <ul
                style={{
                  color: "var(--sepia)",
                  fontSize: "13.5px",
                  lineHeight: 1.7,
                  margin: "10px 0 0",
                  paddingLeft: "18px",
                }}
              >
                <li>Prefer several independent signals over one vanity metric.</li>
                <li>Keep student verification separate from builder quality.</li>
                <li>Favor recent, inspectable, public evidence.</li>
                <li>Make weights and thresholds editable in configuration.</li>
              </ul>
            </div>
          </div>
        </Panel>

        <Panel title="How the score is built" meta="Weighted components">
          <div className="grid gap-3 md:grid-cols-2">
            {components.map((component) => (
              <div
                key={component.name}
                style={{
                  border: "1px solid var(--line-soft)",
                  borderRadius: "6px",
                  padding: "15px 16px",
                }}
              >
                <div className="flex items-baseline justify-between gap-3">
                  <p style={{ fontSize: "16px", margin: 0 }}>
                    {component.name}
                  </p>
                  <span
                    className="num"
                    style={{
                      color: "var(--ink)",
                      fontSize: "20px",
                      fontWeight: 500,
                    }}
                  >
                    {component.weight}
                  </span>
                </div>
                <p
                  style={{
                    color: "var(--sepia)",
                    fontSize: "13px",
                    margin: "7px 0 0",
                  }}
                >
                  {component.description}
                </p>
                <p
                  style={{
                    color: "var(--sepia-2)",
                    fontSize: "12px",
                    lineHeight: 1.55,
                    margin: "9px 0 0",
                  }}
                >
                  {component.details}
                </p>
              </div>
            ))}
          </div>
          <div
            style={{
              background: "var(--bg-sunk)",
              borderRadius: "5px",
              color: "var(--sepia)",
              fontSize: "12.5px",
              lineHeight: 1.55,
              marginTop: "16px",
              padding: "11px 13px",
            }}
          >
            Each component is normalized to a 0–100 sub-score. The final score
            is the weighted sum of those sub-scores, capped at 100. The
            configured weights add up to 100%.
          </div>
        </Panel>

        <Panel title="Scoring details" meta="Current implementation">
          <div style={{ overflowX: "auto" }}>
            <table className="dtable">
              <thead>
                <tr>
                  <th>Component</th>
                  <th>What earns points</th>
                  <th>What it does not mean</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>GitHub activity</td>
                  <td>
                    Up to 40 points for recent commits, 25 for repository
                    count, follower points, and a 5-point recency bonus.
                  </td>
                  <td>Commit volume alone does not establish project quality.</td>
                </tr>
                <tr>
                  <td>Project quality</td>
                  <td>
                    Stars, forks, README quality, descriptions, and an
                    originality proxy are scored per project, then averaged.
                  </td>
                  <td>Popularity is not the same as technical merit.</td>
                </tr>
                <tr>
                  <td>Hackathons</td>
                  <td>
                    Participation, prizes, and a one-time grand-prize or
                    first-place bonus.
                  </td>
                  <td>A lack of hackathon data is not evidence of a lack of ability.</td>
                </tr>
                <tr>
                  <td>Tech stack</td>
                  <td>
                    Two points per matched target technology, scaled to a
                    0–100 component score and capped at the configured maximum.
                  </td>
                  <td>Stack fit is specific to the current use case, not universal quality.</td>
                </tr>
                <tr>
                  <td>Student status</td>
                  <td>
                    Confidence from bio language, known .edu domains,
                    university cities, explicit affiliation, and company
                    fields.
                  </td>
                  <td>It is probabilistic and can be stale or incomplete.</td>
                </tr>
                <tr>
                  <td>Online presence</td>
                  <td>
                    Websites, social profiles, public repositories, research,
                    multiple sources, and manual prospecting.
                  </td>
                  <td>Being less visible online should not be treated as a negative trait.</td>
                </tr>
                <tr>
                  <td>Network signals</td>
                  <td>
                    Multiple source platforms and projects with multiple team
                    members.
                  </td>
                  <td>Solo work can be excellent and is not penalized directly.</td>
                </tr>
              </tbody>
            </table>
          </div>
        </Panel>

        <div className="grid gap-6 lg:grid-cols-2">
          <Panel title="Student verification" meta="Separate from builder quality">
            <p
              style={{
                color: "var(--sepia)",
                fontSize: "14px",
                lineHeight: 1.65,
                margin: 0,
              }}
            >
              Student status is inferred from public profile evidence. A
              profile can accumulate confidence from several signals, but the
              detector does not claim certainty about enrollment or graduation
              date.
            </p>
            <div
              className="grid gap-2 sm:grid-cols-2"
              style={{ marginTop: "16px" }}
            >
              {[
                ["Bio language", "+0.35", "“student at”, “PhD candidate”, and similar phrases"],
                ["Known university email", "+0.40", "A recognized university domain"],
                ["University stated", "+0.35", "A matched university in the source record"],
                ["Location proximity", "+0.15", "A known university city"],
                ["Company field", "+0.25", "A company field matching a university"],
              ].map(([label, value, description]) => (
                <div
                  key={label}
                  style={{
                    borderTop: "1px solid var(--line-soft)",
                    paddingTop: "9px",
                  }}
                >
                  <div className="flex items-baseline justify-between gap-2">
                    <span style={{ fontSize: "13.5px" }}>{label}</span>
                    <span className="num" style={{ color: "var(--sepia)", fontSize: "12px" }}>
                      {value}
                    </span>
                  </div>
                  <p style={{ color: "var(--sepia-2)", fontSize: "11.5px", lineHeight: 1.45, margin: "4px 0 0" }}>
                    {description}
                  </p>
                </div>
              ))}
            </div>
          </Panel>

          <Panel title="Tags and review queues" meta="Not independent scores">
            <p
              style={{
                color: "var(--sepia)",
                fontSize: "14px",
                lineHeight: 1.65,
                margin: 0,
              }}
            >
              Tags are filters for different review goals. They require both a
              minimum total score and at least two supporting signals.
            </p>
            <div style={{ marginTop: "16px" }}>
              <div
                style={{
                  borderBottom: "1px solid var(--line-soft)",
                  padding: "11px 0",
                }}
              >
                <div className="flex items-baseline justify-between gap-3">
                  <span className="badge badge-guild">Guild candidate</span>
                  <span className="num" style={{ fontSize: "13px" }}>
                    ≥ 40
                  </span>
                </div>
                <p style={{ color: "var(--sepia-2)", fontSize: "12px", lineHeight: 1.5, margin: "8px 0 0" }}>
                  At least two of: active GitHub profile, relevant stack, or
                  verified student status.
                </p>
              </div>
              <div style={{ padding: "11px 0 0" }}>
                <div className="flex items-baseline justify-between gap-3">
                  <span className="badge badge-drf">Investment candidate</span>
                  <span className="num" style={{ fontSize: "13px" }}>
                    ≥ 45
                  </span>
                </div>
                <p style={{ color: "var(--sepia-2)", fontSize: "12px", lineHeight: 1.5, margin: "8px 0 0" }}>
                  At least two of: a project, a hackathon win, or a project
                  with multiple team members.
                </p>
              </div>
            </div>
          </Panel>
        </div>

        <Panel title="Formative paper score" meta="Semantic Scholar">
          <div className="grid gap-6 md:grid-cols-[1fr_1fr]">
            <div>
              <p
                style={{
                  fontSize: "18px",
                  lineHeight: 1.45,
                  margin: 0,
                }}
              >
                Papers are ranked for formative impact, not just raw citation
                count.
              </p>
              <p
                style={{
                  color: "var(--sepia)",
                  fontSize: "13.5px",
                  lineHeight: 1.65,
                  margin: "12px 0 0",
                }}
              >
                The collector combines influential citations, citations per
                year, venue signals, and a small recency bonus. This gives
                recent work a chance to surface without allowing recency to
                dominate the ranking.
              </p>
            </div>
            <div
              style={{
                borderLeft: "1px solid var(--line)",
                paddingLeft: "20px",
              }}
            >
              {[
                ["Influential citations", "40%", "2× influential citations"],
                ["Citation velocity", "30%", "1.5× citations per year"],
                ["Venue signal", "20%", "Top conference, journal, or conference type"],
                ["Recency", "10%", "Bonus for recent papers already being cited"],
              ].map(([label, weight, formula]) => (
                <div
                  key={label}
                  className="flex items-baseline justify-between gap-3"
                  style={{
                    borderBottom: "1px solid var(--line-soft)",
                    padding: "8px 0",
                  }}
                >
                  <span style={{ fontSize: "13px" }}>{label}</span>
                  <span className="num" style={{ color: "var(--sepia)", fontSize: "12px", whiteSpace: "nowrap" }}>
                    {weight} · {formula}
                  </span>
                </div>
              ))}
            </div>
          </div>
        </Panel>

        <Panel title="Data sources" meta="Public and manually curated">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {sources.map((source) => (
              <div
                key={source.name}
                style={{
                  borderTop: "1px solid var(--line-soft)",
                  paddingTop: "11px",
                }}
              >
                <p style={{ fontSize: "15px", margin: 0 }}>{source.name}</p>
                <p style={{ color: "var(--sepia-2)", fontSize: "12px", lineHeight: 1.55, margin: "6px 0 0" }}>
                  {source.role}
                </p>
              </div>
            ))}
          </div>
          <p
            style={{
              borderTop: "1px solid var(--line-soft)",
              color: "var(--sepia-2)",
              fontSize: "12px",
              lineHeight: 1.55,
              margin: "18px 0 0",
              paddingTop: "14px",
            }}
          >
            The current discovery scope is US and Canada. International
            students affiliated with a US or Canadian institution can still be
            retained when the institution match is strong.
          </p>
        </Panel>

        <Panel title="Where this came from" meta="Research and industry context">
          <div className="flex flex-col" style={{ gap: "18px" }}>
            <div
              style={{
                background: "var(--bg-sunk)",
                borderRadius: "5px",
                color: "var(--sepia)",
                fontSize: "13.5px",
                lineHeight: 1.65,
                padding: "13px 15px",
              }}
            >
              There is no published, canonical formula for tracking promising
              university builders. This system is an explicit, configurable
              heuristic informed by adjacent research on software
              contribution, developer competencies, student GitHub use, and
              multi-source talent intelligence.
            </div>
            {references.map((reference) => (
              <div
                key={reference.title}
                style={{
                  borderBottom: "1px solid var(--line-soft)",
                  paddingBottom: "16px",
                }}
              >
                <a
                  href={reference.href}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-link"
                  style={{ fontSize: "16px" }}
                >
                  {reference.title}
                </a>
                <p
                  style={{
                    color: "var(--sepia-2)",
                    fontSize: "11.5px",
                    margin: "6px 0 0",
                  }}
                >
                  {reference.citation}
                </p>
                <p
                  style={{
                    color: "var(--sepia)",
                    fontSize: "13px",
                    lineHeight: 1.6,
                    margin: "8px 0 0",
                  }}
                >
                  {reference.note}
                </p>
              </div>
            ))}
          </div>
        </Panel>

        <Panel title="Limitations and responsible use" meta="Read the evidence">
          <div className="grid gap-3 md:grid-cols-2">
            {[
              ["Visibility bias", "Public GitHub, papers, and profiles overrepresent people who publish work and use English-language platforms."],
              ["Platform bias", "A builder with no GitHub, no public papers, or no hackathon history may still be exceptional."],
              ["Staleness", "Student status, affiliations, projects, and activity can change between refreshes."],
              ["Proxy limits", "Stars, followers, commits, and venue labels are imperfect proxies and can be gamed."],
              ["False positives", "Identity matching can connect records belonging to different people, so important decisions require review."],
              ["Human judgment", "The score prioritizes investigation. It should not be used as an automatic rejection, hiring, admissions, or investment decision."],
            ].map(([title, description]) => (
              <div key={title} style={{ borderTop: "1px solid var(--line-soft)", paddingTop: "11px" }}>
                <p style={{ fontSize: "14px", margin: 0 }}>{title}</p>
                <p style={{ color: "var(--sepia-2)", fontSize: "12px", lineHeight: 1.55, margin: "5px 0 0" }}>
                  {description}
                </p>
              </div>
            ))}
          </div>
        </Panel>
      </div>
    </div>
  );
}
