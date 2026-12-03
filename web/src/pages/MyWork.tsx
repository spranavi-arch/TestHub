import { ClipboardList } from "lucide-react";
import { Link } from "react-router";

import { EmptyState } from "../components/ui/EmptyState";
import { PageHeader } from "./PageHeader";

export function MyWork() {
  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="My Work" subtitle="Your active test runs, testing queue and messages, across all projects." />
      <EmptyState
        icon={ClipboardList}
        title="Nothing assigned to you yet"
        text="Test runs assigned to you will appear here once test runs are available."
        action={
          <Link to="/projects" className="text-sm font-medium text-brand hover:underline">
            Go to projects
          </Link>
        }
      />
    </div>
  );
}
