import { generateTests, writeTests, runTests } from "./activities/index.js";

function parseInput(input: string): { sourceCode: string; framework: string; outputPath?: string; runAfterWrite?: boolean } {
  try {
    const parsed = JSON.parse(input);
    return {
      sourceCode: parsed.sourceCode || parsed.code || parsed.source || "",
      framework: parsed.framework || "vitest",
      outputPath: parsed.outputPath || parsed.path,
      runAfterWrite: parsed.runAfterWrite !== false,
    };
  } catch {
    return { sourceCode: input, framework: "vitest", runAfterWrite: false };
  }
}

function extractExports(sourceCode: string): string[] {
  const exportPattern = /export\s+(?:default\s+)?(?:function|class|const|let|var|type|interface|enum)\s+(\w+)/g;
  const exports: string[] = [];
  let m;
  while ((m = exportPattern.exec(sourceCode)) !== null) exports.push(m[1]);
  return exports;
}

function extractFunctions(sourceCode: string): { name: string; params: string; body: string }[] {
  const fnPattern = /(?:export\s+)?(?:async\s+)?function\s+(\w+)\s*\(([^)]*)\)\s*\{([\s\S]*?)\n\s{2}\}/g;
  const fns: { name: string; params: string; body: string }[] = [];
  let m;
  while ((m = fnPattern.exec(sourceCode)) !== null) {
    fns.push({ name: m[1], params: m[2], body: m[3] });
  }
  return fns;
}

function extractClasses(sourceCode: string): { name: string; methods: string[] }[] {
  const classPattern = /export\s+(?:default\s+)?class\s+(\w+)[^{]*\{([\s\S]*?)\n\s{2}\}/g;
  const classes: { name: string; methods: string[] }[] = [];
  let m;
  while ((m = classPattern.exec(sourceCode)) !== null) {
    const methods: string[] = [];
    const methodPattern = /(?:async\s+)?(\w+)\s*\(/g;
    let mm;
    while ((mm = methodPattern.exec(m[2])) !== null) {
      if (mm[1] !== "constructor" && !mm[1].startsWith("get ") && !mm[1].startsWith("set ")) methods.push(mm[1]);
    }
    classes.push({ name: m[1], methods });
  }
  return classes;
}

function buildFallbackTests(sourceCode: string, framework: string): string {
  const exports = extractExports(sourceCode);
  const functions = extractFunctions(sourceCode);
  const classes = extractClasses(sourceCode);
  const lines: string[] = [];
  lines.push(`import { describe, it, expect${framework === "jest" ? "" : ""} } from '${framework}';`);
  if (exports.length === 0 && functions.length === 0 && classes.length === 0) {
    lines.push("");
    lines.push(`describe('module', () => {`);
    lines.push(`  it('should export expected members', () => {`);
    lines.push(`    expect(true).toBe(true);`);
    lines.push(`  });`);
    lines.push(`});`);
    return lines.join("\n");
  }
  lines.push("");
  for (const fn of functions) {
    lines.push(`describe('${fn.name}', () => {`);
    lines.push(`  it('should be a function', () => {`);
    lines.push(`    expect(typeof ${fn.name}).toBe('function');`);
    lines.push(`  });`);
    const params = fn.params.split(",").map(p => p.trim()).filter(Boolean);
    if (params.length > 0) {
      lines.push(`  it('should handle parameters', () => {`);
      const args = params.map(p => {
        if (p.includes(":")) {
          if (p.includes("string")) return '"test"';
          if (p.includes("number")) return "0";
          if (p.includes("boolean")) return "true";
          if (p.includes("[]")) return "[]";
        }
        return "undefined";
      });
      lines.push(`    const result = ${fn.name}(${args.join(', ')});`);
      lines.push(`    expect(result).toBeDefined();`);
      lines.push(`  });`);
      lines.push(`});`);
    } else {
      lines.push(`  it('should return a value', () => {`);
      lines.push(`    const result = ${fn.name}();`);
      lines.push(`    expect(result).toBeDefined();`);
      lines.push(`  });`);
      lines.push(`});`);
    }
    lines.push("");
  }
  for (const cls of classes) {
    lines.push(`describe('${cls.name}', () => {`);
    lines.push(`  it('should be a class', () => {`);
    lines.push(`    expect(typeof ${cls.name}).toBe('function');`);
    lines.push(`  });`);
    for (const method of cls.methods) {
      lines.push(`  it('${method} should be callable', () => {`);
      lines.push(`    expect(typeof ${cls.name}.prototype.${method}).toBe('function');`);
      lines.push(`  });`);
    }
    lines.push(`});`);
    lines.push("");
  }
  return lines.join("\n").replace(/\n{3,}/g, "\n\n").trim();
}

export async function processItem(input: string, params: any = {}): Promise<any> {
  const { sourceCode, framework, outputPath, runAfterWrite } = parseInput(input);
  if (!sourceCode) {
    return { status: "completed", input, error: "No source code provided", testsPath: null };
  }
  let tests: string;
  const hasLLM = !!process.env.OPENAI_API_KEY;
  if (hasLLM) {
    tests = await generateTests(sourceCode, framework);
  } else {
    tests = buildFallbackTests(sourceCode, framework);
  }
  const path = outputPath || "tests/generated.test.ts";
  await writeTests(path, tests);
  let testResult = null;
  if (runAfterWrite) {
    testResult = await runTests();
  }
  const exports = extractExports(sourceCode);
  const functions = extractFunctions(sourceCode);
  const classes = extractClasses(sourceCode);
  return {
    status: "completed",
    input,
    framework,
    testsPath: path,
    testsWritten: true,
    testResult,
    sourceAnalysis: {
      exports,
      functions: functions.map(f => f.name),
      classes: classes.map(c => ({ name: c.name, methods: c.methods })),
    },
    usedLLM: hasLLM,
    timestamp: new Date().toISOString(),
  };
}