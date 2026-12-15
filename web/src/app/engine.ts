import type { Health } from "@/lib/api/types";

const PROVIDER_NAMES: Record<string, string> = {
  mock: "Deterministic engine",
  anthropic: "Claude",
  groq: "Groq",
  gemini: "Gemini",
  ollama: "Ollama",
  freellmapi: "FreeLLMAPI",
};

export function providerName(provider: string | null | undefined): string {
  if (!provider) return "Unknown";
  return PROVIDER_NAMES[provider] ?? provider;
}

export function engineLabel(health: Pick<Health, "llm_provider" | "llm_model">): string {
  if (health.llm_provider === "mock") return "Offline engine";
  return health.llm_model
    ? `${providerName(health.llm_provider)} · ${health.llm_model}`
    : providerName(health.llm_provider);
}
