import { useNavigate } from "react-router";
import { toast } from "sonner";

import { ApiError } from "@/lib/api/client";
import { useAddSample, useUploadDataset } from "@/lib/api/hooks";
import type { Dataset } from "@/lib/api/types";
import { datasetName } from "@/lib/format";

/** Upload / add-sample flows that land the user in the new dataset's workspace. */
export function useDatasetIntake(projectId: string) {
  const navigate = useNavigate();
  const upload = useUploadDataset(projectId);
  const addSample = useAddSample(projectId);

  const settle = (dataset: Dataset) => {
    if (dataset.processing_status === "FAILED") {
      toast.error(`Couldn’t process ${dataset.filename}`, {
        description: dataset.processing_error ?? "The file could not be read as a table.",
      });
      return;
    }
    toast.success(`${datasetName(dataset.filename)} is ready`, {
      description: `${dataset.row_count?.toLocaleString() ?? 0} rows · ${dataset.column_count ?? 0} columns profiled`,
    });
    navigate(`/projects/${projectId}/datasets/${dataset.id}`);
  };

  const fail = (title: string) => (error: unknown) =>
    toast.error(title, { description: error instanceof ApiError ? error.message : undefined });

  return {
    uploadFile: (file: File) =>
      upload.mutate(file, { onSuccess: settle, onError: fail(`Couldn’t upload ${file.name}`) }),
    addSample: (sampleId: string) =>
      addSample.mutate(sampleId, { onSuccess: settle, onError: fail("Couldn’t add the sample dataset") }),
    uploading: upload.isPending,
    addingSample: addSample.isPending ? addSample.variables : null,
  };
}
