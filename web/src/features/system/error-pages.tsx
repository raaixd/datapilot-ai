import { Compass, TriangleAlert } from "lucide-react";
import { isRouteErrorResponse, useNavigate, useRouteError } from "react-router";

import { LogoMark } from "@/components/logo";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { ApiError } from "@/lib/api/client";

export function NotFoundPage({
  title = "Page not found",
  description = "The page you’re looking for doesn’t exist or was deleted.",
}: {
  title?: string;
  description?: string;
}) {
  const navigate = useNavigate();
  return (
    <EmptyState
      className="py-32"
      icon={<Compass />}
      title={title}
      description={description}
      action={<Button onClick={() => navigate("/")}>Back to projects</Button>}
    />
  );
}

/** Rendered inside a page when a query fails; 404s read as "not found", everything else as an error. */
export function QueryErrorState({ error, entity = "page" }: { error: unknown; entity?: string }) {
  if (error instanceof ApiError && error.status === 404) {
    return (
      <NotFoundPage
        title={`This ${entity} doesn’t exist`}
        description={`It may have been deleted, or the link is wrong.`}
      />
    );
  }
  return (
    <EmptyState
      className="py-32"
      icon={<TriangleAlert />}
      title="Something went wrong"
      description={error instanceof Error ? error.message : "An unexpected error occurred."}
      action={<Button onClick={() => window.location.reload()}>Reload</Button>}
    />
  );
}

export function RouteErrorPage() {
  const error = useRouteError();
  const message = isRouteErrorResponse(error)
    ? `${error.status} ${error.statusText}`
    : error instanceof Error
      ? error.message
      : "An unexpected error occurred.";
  return (
    <div className="grid min-h-dvh place-items-center bg-bg px-6">
      <div className="max-w-sm text-center">
        <LogoMark className="mx-auto mb-6 size-8" />
        <h1 className="text-base font-semibold">Veridex hit an unexpected error</h1>
        <p className="mt-2 font-mono text-xs break-words text-fg-subtle">{message}</p>
        <div className="mt-6 flex justify-center gap-2">
          <Button onClick={() => window.location.reload()}>Reload</Button>
          <Button variant="ghost" onClick={() => window.location.assign("/")}>
            Go home
          </Button>
        </div>
      </div>
    </div>
  );
}
