import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";

import { api, ApiError } from "@/lib/api/client";
import { keys } from "@/lib/api/hooks";
import type { Dataset, Project, ProjectList, SampleList } from "@/lib/api/types";

const SAMPLE_PROJECT_NAME = "Sample workspace";

/** Creates (or reuses) a project pre-loaded with the bundled sample datasets, then opens the first one. */
export function useSampleWorkspace() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [pending, setPending] = useState(false);

  const start = async () => {
    setPending(true);
    try {
      const { projects } = await api.get<ProjectList>("/projects");
      let project: Project | undefined = projects.find((p) => p.name === SAMPLE_PROJECT_NAME);
      project ??= await api.post<Project>("/projects", {
        name: SAMPLE_PROJECT_NAME,
        description:
          "Two bundled datasets with different schemas — retail orders and e-commerce transactions.",
      });

      const { datasets } = await api.get<{ datasets: Dataset[] }>(`/projects/${project.id}/datasets`);
      let first = datasets.at(-1);
      if (!datasets.length) {
        const { samples } = await api.get<SampleList>("/samples");
        for (const sample of samples) {
          const dataset = await api.post<Dataset>(`/projects/${project.id}/samples/${sample.id}`);
          first ??= dataset;
        }
      }

      await qc.invalidateQueries({ queryKey: keys.projects });
      navigate(first ? `/projects/${project.id}/datasets/${first.id}` : `/projects/${project.id}`);
    } catch (error) {
      toast.error("Couldn’t set up the sample workspace", {
        description: error instanceof ApiError ? error.message : undefined,
      });
    } finally {
      setPending(false);
    }
  };

  return { start, pending };
}
