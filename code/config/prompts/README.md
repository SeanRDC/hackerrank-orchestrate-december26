# Prompt prefixes

Static, versioned system-prompt prefixes per role (`<role>.v<N>.md`) are added with the agent stage. They must
be byte-identical across cases (no timestamps, case IDs, or unsorted keys) to maximize Groq prompt-cache reuse
(docs/architecture_spec.md §4.2). The version string is part of every checkpoint `input_hash`.
