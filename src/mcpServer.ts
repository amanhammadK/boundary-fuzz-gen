import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { run } from "./workflow.js";

export const server = new Server(
  { name: "test-generator-workflow", version: "1.0.0" },
  { capabilities: { tools: {} } }
);

server.setRequestHandler("list_tools", async () => ({
  tools: [
    {
      name: "generate_tests",
      description: "Generate unit tests for a source file using an LLM",
      inputSchema: { type: "object", properties: {          sourceCode: { type: "string", description: "The source code to test" },
          framework: { type: "string", description: "Test framework: vitest or jest" },
      }, required: ["sourceCode"] },
    },
  ],
}));

server.setRequestHandler("call_tool", async (request) => {
  const { name, arguments: args } = request.params;
  if (name === "generate_tests") {
    const result = await run(args);
    return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
  }
  throw new Error("Unknown tool");
});
