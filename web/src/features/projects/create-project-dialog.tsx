import { useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter } from "@/components/ui/dialog";
import { FieldHint, Input, Label, Textarea } from "@/components/ui/input";
import { ApiError } from "@/lib/api/client";
import { useCreateProject } from "@/lib/api/hooks";

export function CreateProjectDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const navigate = useNavigate();
  const createProject = useCreateProject();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState<string | null>(null);

  const reset = () => {
    setName("");
    setDescription("");
    setError(null);
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) reset();
        onOpenChange(next);
      }}
    >
      <DialogContent
        title="New project"
        description="Projects group related datasets, questions and reports."
      >
        <form
          onSubmit={async (event) => {
            event.preventDefault();
            const trimmed = name.trim();
            if (!trimmed) return;
            setError(null);
            try {
              const project = await createProject.mutateAsync({
                name: trimmed,
                description: description.trim() || null,
              });
              reset();
              onOpenChange(false);
              toast.success(`Created “${project.name}”`);
              navigate(`/projects/${project.id}`);
            } catch (err) {
              setError(err instanceof ApiError ? err.message : "Something went wrong. Try again.");
            }
          }}
        >
          <div className="space-y-4">
            <div>
              <Label htmlFor="project-name">Name</Label>
              <Input
                id="project-name"
                autoFocus
                placeholder="Q4 revenue review"
                value={name}
                maxLength={128}
                onChange={(event) => setName(event.target.value)}
                aria-invalid={Boolean(error)}
              />
              {error ? <FieldHint className="text-critical">{error}</FieldHint> : null}
            </div>
            <div>
              <Label htmlFor="project-description">
                Description <span className="font-normal text-fg-subtle">· optional</span>
              </Label>
              <Textarea
                id="project-description"
                placeholder="What are you trying to learn?"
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
            <Button type="submit" variant="primary" disabled={!name.trim()} loading={createProject.isPending}>
              Create project
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
