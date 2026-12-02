# Architecture

## Agent graph

```text
travel_concierge                         LlmAgent · Flash · Coordinator
├── trip_options_scout                   SequentialAgent
│   ├── parallel_flight_hotel_search     ParallelAgent
│   │   ├── flight_scout                 LlmAgent · Flash → output_key=flight_options
│   │   └── hotel_scout                  LlmAgent · Flash → output_key=hotel_options
│   └── options_synthesizer              LlmAgent · Flash (budget-aware packages)
├── flight_specialist                    LlmAgent · Flash · search + HITL hold
├── hotel_specialist                     LlmAgent · Flash · search + HITL booking
├── itinerary_planner                    SequentialAgent
│   ├── itinerary_drafter                LlmAgent · Pro · tools: trip summary, weather
│   ├── itinerary_refinement_loop        LoopAgent (max 2)
│   │   ├── itinerary_critic             LlmAgent · Pro · output_schema=ItineraryCritique
│   │   ├── itinerary_quality_gate       BaseAgent (deterministic escalate on approval)
│   │   └── itinerary_refiner            LlmAgent · Pro · output_schema=Itinerary
│   └── itinerary_presenter              LlmAgent · Flash
└── tools: record_trip_request, record_traveler_preference, get_current_trip_summary,
           list_supported_destinations, get_daily_weather_forecast,
           destination_researcher (AgentTool → google_search),
           add_trip_to_google_calendar (OAuth + HITL), preload_memory
```

## Why these patterns

| Pattern | Where | Why |
|---|---|---|
| **Coordinator** | `travel_concierge` | One conversational front door that keeps the trip brief and hands focused work to specialists with small tool sets (better tool selection, smaller prompts). |
| **Parallel → Sequential (fan-out/fan-in)** | `trip_options_scout` | Flight and hotel searches are independent and slow, so running them in parallel cuts latency. Each scout writes its own state key (no write races) and a synthesizer combines them. |
| **Sequential + Loop (generator–critic)** | `itinerary_planner` | Planning benefits from reflection: a Pro critic scores the draft against the brief, a *deterministic* gate decides whether to stop (no LLM-decided loop exit), and a Pro refiner fixes the issues. The loop is capped at 2 rounds to bound cost. |
| **AgentTool** | `destination_researcher` | Keeps built-in Google Search in its own agent, separate from the function tools, and returns grounded facts to the coordinator. |
| **Human-in-the-loop** | booking and calendar tools | `require_confirmation=True` makes ADK stop before execution and ask for explicit approval of the exact call. |

> ADK 2.x marks `SequentialAgent`, `ParallelAgent` and `LoopAgent` as deprecated
> in favour of `Workflow`, but `Workflow` can't yet be a sub-agent of an
> `LlmAgent` (the coordinator), so the classic workflow agents are used here.
> Migration path: once that's supported, swap `trip_options_scout` and
> `itinerary_planner` for `Workflow` graphs without touching tools or prompts.

## Request lifecycle

```mermaid
sequenceDiagram
  autonumber
  participant U as Traveler
  participant GP as GuardrailsPlugin
  participant OP as ObservabilityPlugin
  participant C as Coordinator (Flash)
  participant T as Tools
  participant M as Memory Bank
  U->>GP: message
  GP->>GP: injection/PII screen + Model Armor (once per invocation)
  alt blocked
    GP-->>U: safe refusal (model never called)
  else allowed
    GP->>C: continue
    C->>OP: model_call_intent / outcome (JSON, trace id)
    C->>T: tool call (Pydantic-validated)
    OP->>OP: tool_intent (redacted args) / tool_outcome (status, latency)
    GP->>T: policy check (budget, PII in preferences)
    T-->>C: Result model or ToolError{recovery_hint}
    C-->>U: answer
    C-)M: after_agent: redact → background add_events_to_memory
  end
```

## State model

| Key | Scope | Written by | Read by |
|---|---|---|---|
| `trip_request` | session | `record_trip_request` | all specialists (`{trip_request?}` in prompts), guardrails |
| `user:preferences` | **user** (persists across sessions) | `record_traveler_preference` | coordinator, specialists, critic |
| `offer_cache_flights` / `offer_cache_hotels` | session | search tools | booking tools, budget policy |
| `bookings` | session | booking tools (after approval) | summary, calendar, budget policy |
| `flight_options`, `hotel_options` | session | parallel scouts (`output_key`) | options synthesizer |
| `draft_itinerary`, `itinerary_critique` | session | drafter/refiner, critic | gate, presenter |
| `memory_saved_event_count` | session | memory callback | memory callback (incremental writes) |

## Context management

* **Compaction:** `EventsCompactionConfig` summarizes older invocations with
  Flash every 6 turns (overlap of 2), and also whenever the prompt passes 60k
  tokens (keeping the last 12 raw events).
* **Context caching:** `ContextCacheConfig` caches the long constitution and
  instruction prefix (min 2,048 tokens, 30-minute TTL).
* **Long-term memory:** `preload_memory` brings in relevant memories at the
  start of a turn; new facts are written incrementally in the background after
  PII redaction.
