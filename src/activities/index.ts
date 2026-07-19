import { llm, configured } from "./llm.js";
import { execFile } from "child_process";
import { promisify } from "util";
const execFileP = promisify(execFile);

export async function readSource(_path: string): Promise<string> {
  return "";
}

export async function generateTests(sourceCode: string, framework = "vitest"): Promise<string> {
  if (!configured()) return `// ${framework} test scaffold (set OPENAI_API_KEY to generate real tests)\ndescribe("generated", () => { it("placeholder", () => { expect(true).toBe(true); }); });`;
  return llm(
    `Write ${framework} unit tests for the following code. Cover edge cases. Only code, no prose.\n\n${sourceCode}`,
    "You are a senior test engineer. Output only test code."
  );
}

export async function writeTests(path: string, content: string): Promise<boolean> {
  const fs = await import("fs/promises");
  await fs.writeFile(path, content, "utf-8");
  return true;
}

export async function runTests(): Promise<{ exitCode: number; output: string }> {
  try {
    const { stdout } = await execFileP("npx", ["vitest", "run"], { timeout: 60000 });
    return { exitCode: 0, output: stdout };
  } catch (e: any) {
    return { exitCode: e.code ?? 1, output: e.stdout || e.message };
  }
}
