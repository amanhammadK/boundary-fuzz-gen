import { llm, configured } from "./llm.js";
import { generateTests, writeTests, runTests } from "./activities/index.js";

export async function run(args: any): Promise<any> {
  const framework = args.framework || "vitest";
  const tests = await generateTests(args.sourceCode, framework);
  const path = args.outputPath || "tests/generated.test.ts";
  await writeTests(path, tests);
  const result = await runTests();
  return { configured: configured(), testsPath: path, ran: result };
}
