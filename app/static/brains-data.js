// What the site says about each brain. Kept in one place so the Brains page
// and each brain's own page always agree. Every brain is the Planner (the
// shared base) plus one course method; they differ only in how they treat
// rivals and what they buy.

const BRAINS = {
  Planner: {
    title: "The control",
    tagline: "Collects, explores and never starts a fight.",
    method: "Constraint satisfaction, A* search, local search",
    image: "img/robot-planner.webp",
    wide: "img/robot-planner.webp",
    plays:
      "The Planner is the shared base every other brain is built on. It explores the unknown city, " +
      "finds its 8 ATMs, and plans trips so its four Ultimas bring home as much cash as possible " +
      "before each day ends. It only shoots back when it is shot at.",
    watch:
      "On Monday its Ultimas fan out to explore. Later they settle into tidy loops: a few ATMs, then home. " +
      "One Ultima keeps scouting until all 8 own ATMs are found.",
    how: [
      ["Explore", "Unknown streets at the edge of what the bank has seen are split among the Ultimas, so they do not explore the same place twice."],
      ["Assign ATMs", "A constraint search gives each free Ultima a set of ATMs. Every trip must fit the cargo space and end home before the day does. It keeps the plan with the most expected cash, then the most even workload."],
      ["Order the visits", "Nearest neighbour gives a first order of the ATMs, then 2 opt swaps pairs of stops while that makes the trip shorter."],
      ["Drive", "A* finds the fastest route on the streets the bank already knows."],
      ["Learn", "Each look at an ATM narrows down how fast it fills, so later trips expect the right amount of cash."],
    ],
    example: {
      setup: "Tuesday, tick 300. Two Ultimas are free, and the bank knows 5 of its ATMs.",
      steps: [
        "The constraint search tries giving each ATM to an Ultima, or skipping it. A choice that would overfill 600 cargo or get home after tick 600 is cut at once, together with everything that would follow from it.",
        "Of the plans left, it keeps the one with the most expected cash: 4 ATMs and about 950 cash. Ties go to the plan whose longest trip is shortest.",
        "2 opt then reorders each trip. Swapping the second and third stop saves 9 ticks, so the swap is kept.",
      ],
      note: "Example numbers, chosen to show the steps.",
    },
    strengths: "Steady and cheap to run: a few seconds of thinking a week, the least of all five.",
    weaknesses: "It never fights for its cash, so it loses the most on the road to robbers.",
  },

  Hunter: {
    title: "The predator",
    tagline: "One Ultima hunts full time. The other three collect.",
    method: "Informed search (A* interception) and expected value",
    image: "img/robot-hunter.webp",
    wide: "img/wide-hunter.webp",
    plays:
      "One of its four Ultimas never collects. It waits near rival vaults and watches for rivals " +
      "carrying cash home. When it sees one, it predicts the rival's route, finds a crossing it can " +
      "reach first, and attacks only when the expected loot beats the expected cost.",
    watch:
      "The hunter is drawn with a spiked marker. Watch it park near a rival vault, then dart off " +
      "to cut a loaded rival off on its way home.",
    how: [
      ["Spot", "Any Ultima of the bank that sees a rival with cash tells the hunter. The bank remembers loaded rivals for 60 ticks."],
      ["Predict", "Rivals drive home on the shortest route, so the Hunter assumes that route too, at the speed the rival's cargo allows."],
      ["Intercept", "One search from the hunter gives its arrival time at every crossing on that route. The meeting point is the first crossing it reaches no later than the rival."],
      ["Decide", "Expected gain is the chance to win times the loot. Expected cost is ammo, the chance to die times what that costs, repairs and driving time. It attacks only if gain is bigger."],
    ],
    example: {
      setup: "Thursday. A rival Ultima carrying about 450 cash is seen 700 m away, driving home.",
      steps: [
        "Its route home has 9 crossings. The hunter can be at the fourth one in 12 ticks, while the rival needs 15. That crossing is the meeting point.",
        "Gain: a duel model gives a 70 percent chance to win, and the loot would be 60 percent of 450, so 0.7 × 270 = 189.",
        "Cost: about 10 shots, a 30 percent chance of losing 40 ticks while dead, some repair time and 12 ticks of driving. Together about 70.",
        "189 is more than 70, so the hunter goes.",
      ],
      note: "Example numbers, chosen to show the steps.",
    },
    strengths: "The biggest robber by far, and the brain that makes fights happen.",
    weaknesses: "With only three collectors its bank brings home less cash, and the loot does not make up for it, least of all on big, quiet maps.",
  },

  Strategist: {
    title: "The calculating opportunist",
    tagline: "Learns who is weak, then strikes when the odds are good.",
    method: "Game theory (payoff tables) and Bayesian beliefs",
    image: "img/robot-strategist.webp",
    wide: "img/wide-strategist.webp",
    plays:
      "The Strategist keeps a running belief about every rival bank: how often it attacks, and how " +
      "often it wins. When it meets a loaded rival, it fills a small attack or avoid table with those " +
      "beliefs and picks the better row. It also routes around streets where aggressive banks were seen.",
    watch:
      "Its Ultimas mostly collect, then suddenly break off to chase a loaded rival for a short while, " +
      "and go back to work.",
    how: [
      ["Believe", "Each rival bank starts at 50 percent aggressive and 50 percent strong. Every meeting and every fight that ends in a death moves those numbers."],
      ["Weigh", "When a loaded rival is in line of fire, a 2 by 2 table scores attacking or avoiding, against a rival that attacks anyway or leaves it alone."],
      ["Strike", "If attacking is worth more on average, it shoots and follows the rival for up to 40 ticks."],
      ["Avoid", "Streets near recently seen aggressive rivals count as longer in its route search, so its trips go around them."],
    ],
    example: {
      setup: "A Planner Ultima with 400 cash drives past at 40 m.",
      steps: [
        "Beliefs: Planners almost never attack (about 5 percent) and lose most of their fights.",
        "Attack row: if the Planner fights back the expected cash is +60, if not +95. Avoid row: −20 and 0.",
        "Weighted by the 5 percent: attack ≈ +93, avoid ≈ −1. It attacks.",
      ],
      note: "Example numbers, chosen to show the steps.",
    },
    strengths: "Robs carefully: it picks weak targets and rarely gets killed for it.",
    weaknesses: "Chasing costs collecting time, so its extra loot only about evens out.",
  },

  Tactician: {
    title: "The duelist",
    tagline: "Never looks for a fight, but plays the ones it gets.",
    method: "Expectimax search with chance nodes",
    image: "img/robot-tactician.webp",
    wide: "img/wide-tactician.webp",
    plays:
      "The Tactician collects like the Planner. When a rival shoots at it, it searches a few ticks " +
      "ahead over moving toward the rival, holding, or backing away, with chance nodes for every hit " +
      "and miss and for what the rival might do. A nearby teammate can drive over and join the fight.",
    watch:
      "Under fire its Ultimas usually back off toward a teammate or toward home. Click one to see " +
      "the expected cash of every option in the Why panel.",
    how: [
      ["Picture", "The fight is placed on one straight line (fights happen along a street), with each fighter's HP, ammo, reload and cargo."],
      ["Search", "For each tick ahead: our move, then the rival's move as chance (80 percent it follows the usual fight rule), then every shot hits or misses."],
      ["Score", "Leaves are scored in cash: loot for a kill, minus what we lose, minus ammo and repair time."],
      ["Team up", "If only one of ours is in the fight, the nearest healthy teammate drives toward it and joins the search once in range."],
    ],
    example: {
      setup: "An Ultima carrying 400 cash is shot at from 60 m.",
      steps: [
        "Backing away toward a teammate: expected −25 cash.",
        "Holding and shooting back: expected −120 cash.",
        "Driving at the rival: expected −170 cash.",
        "It backs away while still shooting when it can.",
      ],
      note: "Example numbers, chosen to show the steps.",
    },
    strengths: "Loses less cash on the road than the Planner it is built on.",
    weaknesses: "The most expensive thinking of all five brains, for a gain the tests cannot prove.",
  },

  Convoy: {
    title: "The team player",
    tagline: "A courier moves cash, and teammates rescue each other.",
    method: "Multi robot coordination (meeting point search)",
    image: "img/robot-convoy.webp",
    wide: "img/wide-convoy.webp",
    plays:
      "One Ultima is a courier. Collectors that finish a trip can hand their cash to it in the field " +
      "and go straight back to work, while the courier carries it home. When a loaded Ultima is attacked, " +
      "a teammate races to meet it and takes the cash to safety.",
    watch:
      "The courier is drawn with a diamond marker. Watch for two green Ultimas meeting mid street, " +
      "followed by a handover in the event list.",
    how: [
      ["Search", "One search from each Ultima over the known streets gives the meeting point where the later of the two arrives soonest. Streets near rivals count as longer."],
      ["Check", "A meeting happens only if the collector saves at least 10 ticks more than the courier's detour costs, and the courier still gets home in time."],
      ["Hand over", "Within 30 m the collector hands over all its cash in one tick and is free again."],
      ["Rescue", "When a loaded Ultima is shot at, the teammate who can meet it soonest drives toward it, and the cash changes hands before the victim is likely to die."],
    ],
    example: {
      setup: "A collector finishes its trip with 350 cash, 900 m from home. The courier is 400 m away.",
      steps: [
        "The meeting search finds a crossing both reach in 9 ticks.",
        "The collector saves 22 ticks of driving home. The courier's detour costs 6 ticks.",
        "22 minus 6 is 16, more than 10, so they meet. The collector hands over and starts a new trip.",
      ],
      note: "Example numbers, chosen to show the steps.",
    },
    strengths: "Keeps collectors working and moves about 1,200 cash a week through handovers.",
    weaknesses: "Rescues are rare: most attacks end in a few ticks, before a teammate can arrive.",
  },
};
