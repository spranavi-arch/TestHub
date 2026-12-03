import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router";

import { api, errorText } from "../api/client";
import { keys } from "../api/hooks";
import type { Project } from "../api/types";
import { suggestKey } from "../lib/format";
import { Button } from "./ui/Button";
import { Field, FormError } from "./ui/Field";
import { Input, Textarea } from "./ui/Input";
import { Modal } from "./ui/Modal";
import { useToast } from "./ui/Toast";

export function CreateProjectModal({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
}) {
  const [name, setName] = useState("");
  const [key, setKey] = useState("");
  const [keyTouched, setKeyTouched] = useState(false);
  const [description, setDescription] = useState("");
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const toast = useToast();

  const create = useMutation({
    mutationFn: () =>
      api<Project>("/projects", {
        method: "POST",
        body: { name, key, description },
      }),
    onSuccess: (project) => {
      queryClient.invalidateQueries({ queryKey: keys.projects });
      queryClient.invalidateQueries({ queryKey: keys.onboarding });
      queryClient.invalidateQueries({ queryKey: keys.me });
      toast(`Project ${project.name} created`);
      close(false);
      navigate(`/projects/${project.id}`);
    },
  });

  function close(o: boolean) {
    if (!o) {
      setName("");
      setKey("");
      setKeyTouched(false);
      setDescription("");
      create.reset();
    }
    onOpenChange(o);
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    create.mutate();
  }

  return (
    <Modal
      open={open}
      onOpenChange={close}
      title="Create project"
      description="A project holds its own test suites, runs and team."
      footer={
        <>
          <Button variant="secondary" onClick={() => close(false)}>
            Cancel
          </Button>
          <Button
            type="submit"
            form="create-project"
            loading={create.isPending}
          >
            Create project
          </Button>
        </>
      }
    >
      <form id="create-project" onSubmit={submit} className="space-y-4">
        <FormError message={create.error ? errorText(create.error) : null} />
        <Field label="Name" htmlFor="project-name">
          <Input
            id="project-name"
            required
            autoFocus
            maxLength={120}
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              if (!keyTouched) setKey(suggestKey(e.target.value));
            }}
            placeholder="Matter Manager"
          />
        </Field>
        <Field
          label="Key"
          htmlFor="project-key"
          hint="2-10 letters or digits. Used as a short code for the project."
        >
          <Input
            id="project-key"
            required
            value={key}
            maxLength={10}
            onChange={(e) => {
              setKeyTouched(true);
              setKey(e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, ""));
            }}
            placeholder="MM"
            className="font-mono uppercase"
          />
        </Field>
        <Field label="Description" htmlFor="project-description">
          <Textarea
            id="project-description"
            value={description}
            maxLength={5000}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="What does this project cover?"
          />
        </Field>
      </form>
    </Modal>
  );
}
