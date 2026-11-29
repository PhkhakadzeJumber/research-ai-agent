/** Screen W1 · Research workspace (Figma page 9): see components/workspace.tsx. */
"use client";

import { useParams } from "next/navigation";

import { WorkspaceScreen } from "@/components/workspace";

export default function WorkspacePage() {
  const { id } = useParams<{ id: string }>();
  return <WorkspaceScreen id={id} />;
}
