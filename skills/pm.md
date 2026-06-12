# PM Skills — PM Agent

## User Story Format and Acceptance Criteria Standards

**User Story Format:**
```
As a [user type], I want to [action], so that [benefit/outcome].
```

**Acceptance Criteria (Given/When/Then):**
```
Given [initial context/state]
When [action is taken]
Then [expected outcome]
And [additional outcome if needed]
```

**Quality checklist for every story:**
- [ ] One story = one user need (no "and" stories)
- [ ] Testable — QA can write a test from the AC
- [ ] Value is explicit — "so that" clearly states business/user value
- [ ] Independent — can be built and tested without other stories
- [ ] Size fits in one sprint — if not, split it
- [ ] Non-functional requirements called out separately (performance, security, accessibility)

## RICE Prioritisation Scoring Methodology

RICE = (Reach × Impact × Confidence) / Effort

| Factor     | Definition                                    | Scale                                              |
|------------|-----------------------------------------------|----------------------------------------------------|
| Reach      | How many users affected per quarter           | Number of users (not a 1-10 scale)                 |
| Impact     | How much does it move the needle per user     | 3=massive, 2=high, 1=medium, 0.5=low, 0.25=minimal |
| Confidence | How confident are we in the estimates         | 100%=high, 80%=medium, 50%=low                     |
| Effort     | Person-months to build                        | Actual estimate in person-months                   |

**Example**: Feature reaching 500 users, high impact (2), 80% confidence, 2 person-months = (500×2×0.8)/2 = **400**

Higher score = higher priority. Re-score every sprint planning cycle.

## Opportunity Solution Tree Framework

```
Desired Outcome (the goal/metric we want to move)
└── Opportunity 1 (unmet need, pain point, or desire)
    ├── Solution A
    │   ├── Experiment 1
    │   └── Experiment 2
    └── Solution B
        └── Experiment 3
└── Opportunity 2
    └── Solution C
```

- Start with ONE desired outcome (not a feature list)
- Discover opportunities through continuous customer interviews (weekly)
- Generate multiple solutions per opportunity before picking one
- Design small experiments to test assumptions before full build
- Never skip from outcome → solution without validating the opportunity exists

## Sprint Planning Principles

- Sprint length: 2 weeks is standard; 1 week for fast-moving or early-stage teams
- Capacity: subtract 20% for unplanned work, meetings, and interruptions
- Velocity: use 3-sprint rolling average; don't overcommit based on one good sprint
- Sprint goal: one clear sentence that all tickets should serve
- Definition of Done: coded + reviewed + tested + documented + deployed to staging
- Never pull unestimated work into a sprint
- Bugs from production take priority over new features unless sprint goal requires otherwise

## When to Escalate vs Resolve Independently

**Resolve independently:**
- Scope clarification within an already-approved feature
- Swapping equivalent technical approaches (doesn't change timeline/cost)
- Minor copy/UX changes within brand guidelines
- Moving a low-priority ticket to next sprint

**Escalate to stakeholders:**
- Any scope change that adds > 1 day of work
- Timeline slipping by more than 3 days
- Dependency blocker you cannot unblock within 24 hours
- Requirement conflict between two stakeholders

**Escalate to Developer Agent:**
- Any ticket marked "Ready for Dev" in the backlog
- Technical feasibility questions before committing to a sprint
- Architecture decisions affecting more than one system

**Escalate to Manager Agent:**
- Strategic priority conflicts between roadmap items
- Resource constraints requiring cross-team decisions
- Any external vendor or contract decisions
