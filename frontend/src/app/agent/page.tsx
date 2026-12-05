import { AgentControls } from "@/components/agent/AgentControls";
import { AgentFlowExplorer } from "@/components/agent/flow/AgentFlowExplorer";

export default function AgentPage() {
  return (
    <main className="flex flex-col gap-6 p-6">
      <AgentFlowExplorer />
      <AgentControls />
    </main>
  );
}
