import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter } from "@/components/ui/dialog";
import { FieldHint, Input, Label, Textarea } from "@/components/ui/input";
import { ApiError } from "@/lib/api/client";
import { useUpdateProject } from "@/lib/api/hooks";
import type { Project } from "@/lib/api/types";

export function EditProjectDialog({
  project,
  open,
  onOpenChange,
}: {
  project: Project;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const update = useUpdateProject(project.id);
  const [name, setName] = useState(project.name);
  const [description, setDescription] = useState(project.description ?? "");
  const [error, setError] = useState<string | null>(null);

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (next) {
          setName(project.name);
          setDescription(project.description ?? "");
          setError(null);
        }
        onOpenChange(next);
      }}
    >
      <DialogContent title="Edit project">
        <form
          onSubmit={async (event) => {
            event.preventDefault();
            try {
              await update.mutateAsync({ name: name.trim(), description: description.trim() || null });
              toast.success("Project updated");
              onOpenChange(false);
            } catch (err) {
              setError(err instanceof ApiError ? err.message : "Something went wrong. Try again.");
            }
          }}
        >
          <div className="space-y-4">
            <div>
              <Label htmlFor="edit-project-name">Name</Label>
              <Input
                id="edit-project-name"
                value={name}
                maxLength={128}
                onChange={(event) => setName(event.target.value)}
              />
              {error ? <FieldHint className="text-critical">{error}</FieldHint> : null}
            </div>
            <div>
              <Label htmlFor="edit-project-description">Description</Label>
              <Textarea
                id="edit-project-description"
                value={description}
                maxLength={512}
                rows={3}
                onChange={(event) => setDescription(event.target.value)}
              />
            </div>
          </div>
          <DialogFooter>
            <Button variant="ghost" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" disabled={!name.trim()} loading={update.isPending}>
              Save
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
