import { Calendar, CircleDollarSign, Hash, KeyRound, Percent, ToggleLeft, Type } from "lucide-react";

import type { SemanticColumn } from "@/lib/api/types";

export function SemanticIcon({
  type,
  className,
}: {
  type: SemanticColumn["semantic_type"];
  className?: string;
}) {
  const props = { className, "aria-hidden": true } as const;
  switch (type) {
    case "currency":
      return <CircleDollarSign {...props} />;
    case "percentage":
      return <Percent {...props} />;
    case "numeric":
      return <Hash {...props} />;
    case "datetime":
      return <Calendar {...props} />;
    case "identifier":
      return <KeyRound {...props} />;
    case "boolean":
      return <ToggleLeft {...props} />;
    default:
      return <Type {...props} />;
  }
}
