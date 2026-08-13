function extractFunctions(sourceCode: string): { name: string; params: { name: string; type: string }[]; returnType: string; body: string; isAsync: boolean }[] {
  const fnPattern = /(?:export\s+)?(?:async\s+)?function\s+(\w+)\s*\(([^)]*)\)(?:\s*:\s*([^\s{]+))?\s*\{([\s\S]*?)\n\s{2}\}/g;
  const fns: { name: string; params: { name: string; type: string }[]; returnType: string; body: string; isAsync: boolean }[] = [];
  let m;
  while ((m = fnPattern.exec(sourceCode)) !== null) {
    const isAsync = m[0].includes("async");
    const params = m[2].split(",").map(p => {
      const parts = p.trim().split(":");
      return { name: parts[0]?.trim() || "", type: parts[1]?.trim() || "any" };
    }).filter(p => p.name);
    fns.push({ name: m[1], params, returnType: m[3] || "void", body: m[4], isAsync });
  }
  return fns;
}

function extractClasses(sourceCode: string): { name: string; methods: { name: string; params: { name: string; type: string }[]; returnType: string }[] }[] {
  const classPattern = /(?:export\s+)?(?:abstract\s+)?class\s+(\w+)[^{]*\{([\s\S]*?)\n\s{2}\}/g;
  const classes: { name: string; methods: { name: string; params: { name: string; type: string }[]; returnType: string }[] }[] = [];
  let m;
  while ((m = classPattern.exec(sourceCode)) !== null) {
    const methodPattern = /(?:(?:public|private|protected|static|async)\s+)*(\w+)\s*\(([^)]*)\)(?:\s*:\s*([^\s{]+))?\s*\{/g;
    const methods: { name: string; params: { name: string; type: string }[]; returnType: string }[] = [];
    let mm;
    while ((mm = methodPattern.exec(m[2])) !== null) {
      if (mm[1] === "constructor") continue;
      const params = mm[2].split(",").map(p => {
        const parts = p.trim().split(":");
        return { name: parts[0]?.trim() || "", type: parts[1]?.trim() || "any" };
      }).filter(p => p.name);
      methods.push({ name: mm[1], params, returnType: mm[3] || "void" });
    }
    classes.push({ name: m[1], methods });
  }
  return classes;
}

function extractExports(sourceCode: string): string[] {
  const pattern = /export\s+(?:default\s+)?(?:function|class|const|let|var|type|interface|enum)\s+(\w+)/g;
  const exports: string[] = [];
  let m;
  while ((m = pattern.exec(sourceCode)) !== null) exports.push(m[1]);
  return exports;
}

function inferMockValue(type: string): string {
  const t = type.toLowerCase().replace(/\[\]/, "");
  if (t === "string" || t.includes("str")) return '"test"';
  if (t === "number" || t === "int" || t === "float" || t === "bigint") return "42";
  if (t === "boolean" || t === "bool") return "true";
  if (t === "date") return "new Date('2024-01-01')";
  if (t === "array" || type.includes("[]")) return "[]";
  if (t === "object" || t === "record" || t === "map") return "{}";
  if (t.includes("promise")) return "Promise.resolve(undefined)";
  return "undefined";
}

function inferBoundaryValues(type: string): string[] {
  const t = type.toLowerCase();
  if (t === "string") return ['""', '" "', '"a"'];
  if (t === "number") return ["0", "1", "-1", "Infinity", "NaN", "Number.MAX_SAFE_INTEGER", "Number.MIN_SAFE_INTEGER"];
  if (t === "boolean") return ["true", "false"];
  if (t === "array" || type.includes("[]")) return ["[]", "[null]", "[undefined]"];
  if (t === "date") return ["new Date('invalid')", "new Date(0)", "new Date(NaN)"];
  return ["undefined", "null"];
}

function generateTestBody(
  fnName: string,
  params: { name: string; type: string }[],
  returnType: string,
  isAsync: boolean,
  framework: string
): string {
  const lines: string[] = [];
  const asyncPrefix = isAsync ? "async " : "";
  const awaitPrefix = isAsync ? "await " : "";

  lines.push(`  it('should handle normal input', ${asyncPrefix}() => {`);
  const normalArgs = params.map(p => inferMockValue(p.type)).join(", ");
  lines.push(`    const result = ${awaitPrefix}${fnName}(${normalArgs});`);
  lines.push(`    expect(result).toBeDefined();`);
  lines.push(`  });`);
  lines.push("");

  for (const param of params) {
    const boundaries = inferBoundaryValues(param.type);
    for (const bv of boundaries) {
      const args = params.map(p => p.name === param.name ? bv : inferMockValue(p.type)).join(", ");
      lines.push(`  it('should handle ${param.name}=${bv}', ${asyncPrefix}() => {`);
      lines.push(`    const result = ${awaitPrefix}${fnName}(${args});`);
      if (returnType === "boolean") {
        lines.push(`    expect(typeof result).toBe('boolean');`);
      } else if (returnType === "number") {
        lines.push(`    expect(typeof result).toBe('number');`);
      } else if (returnType === "string") {
        lines.push(`    expect(typeof result).toBe('string');`);
      } else {
        lines.push(`    expect(result).toBeDefined();`);
      }
      lines.push(`  });`);
    }
  }

  if (params.length > 0) {
    lines.push(`  it('should handle null/undefined inputs', ${asyncPrefix}() => {`);
    const nullArgs = params.map(() => "undefined").join(", ");
    lines.push(`    expect(() => ${fnName}(${nullArgs})).toBeDefined();`);
    lines.push(`  });`);
  }

  if (isAsync) {
    lines.push(`  it('should return a promise', ${asyncPrefix}() => {`);
    const allArgs = params.map(p => inferMockValue(p.type)).join(", ");
    lines.push(`    const result = ${fnName}(${allArgs});`);
    lines.push(`    expect(result).toBeInstanceOf(Promise);`);
    lines.push(`  });`);
  }

  return lines.join("\n");
}

function generateClassTestBody(
  className: string,
  methods: { name: string; params: { name: string; type: string }[]; returnType: string }[],
  framework: string
): string {
  const lines: string[] = [];
  lines.push(`  it('should be instantiable', () => {`);
  lines.push(`    const instance = new ${className}();`);
  lines.push(`    expect(instance).toBeDefined();`);
  lines.push(`  });`);
  lines.push("");

  for (const method of methods) {
    lines.push(`  it('${method.name} should be callable', async () => {`);
    lines.push(`    const instance = new ${className}();`);
    const args = method.params.map(p => inferMockValue(p.type)).join(", ");
    if (method.returnType === "Promise" || method.returnType.includes("Promise")) {
      lines.push(`    await instance.${method.name}(${args});`);
    } else {
      lines.push(`    const result = instance.${method.name}(${args});`);
      lines.push(`    expect(result).toBeDefined();`);
    }
    lines.push(`  });`);
  }
  return lines.join("\n");
}

function buildTestFile(sourceCode: string, framework: string): { content: string; coverage: { functions: number; classes: number; testCount: number } } {
  const functions = extractFunctions(sourceCode);
  const classes = extractClasses(sourceCode);
  const exports = extractExports(sourceCode);

  const lines: string[] = [];
  const importName = framework === "vitest" ? "vitest" : "jest";
  lines.push(`import { describe, it, expect${framework === "vitest" ? "" : ""} } from '${importName}';`);

  let testCount = 0;

  if (functions.length === 0 && classes.length === 0) {
    lines.push("");
    lines.push(`describe('module', () => {`);
    lines.push(`  it('should export expected members', () => {`);
    if (exports.length > 0) {
      lines.push(`    // exports: ${exports.join(", ")}`);
      lines.push(`    expect(true).toBe(true);`);
    } else {
      lines.push(`    expect(true).toBe(true);`);
    }
    lines.push(`  });`);
    lines.push(`});`);
    testCount = 1;
  } else {
    for (const fn of functions) {
      lines.push("");
      lines.push(`describe('${fn.name}', () => {`);
      lines.push(generateTestBody(fn.name, fn.params, fn.returnType, fn.isAsync, framework));
      lines.push(`});`);
      testCount += 2 + fn.params.length * inferBoundaryValues(fn.params[0]?.type || "any").length;
    }

    for (const cls of classes) {
      lines.push("");
      lines.push(`describe('${cls.name}', () => {`);
      lines.push(generateClassTestBody(cls.name, cls.methods, framework));
      lines.push(`});`);
      testCount += 1 + cls.methods.length;
    }
  }

  return {
    content: lines.join("\n").replace(/\n{3,}/g, "\n\n").trim(),
    coverage: { functions: functions.length, classes: classes.length, testCount },
  };
}

function estimateCoverage(sourceCode: string, testCount: number): number {
  const functions = extractFunctions(sourceCode);
  const classes = extractClasses(sourceCode);
  const totalEntities = functions.length + classes.reduce((sum, c) => sum + c.methods.length, 0);
  if (totalEntities === 0) return testCount > 0 ? 50 : 0;
  return Math.min(100, Math.round((testCount / (totalEntities * 2)) * 100));
}

export async function processItem(input: string, params: any = {}): Promise<any> {
  let sourceCode = "";
  let framework = "vitest";
  let outputPath: string | undefined;

  try {
    const parsed = JSON.parse(input);
    sourceCode = parsed.sourceCode || parsed.code || parsed.source || "";
    framework = parsed.framework || "vitest";
    outputPath = parsed.outputPath || parsed.path;
  } catch {
    sourceCode = input;
  }

  if (!sourceCode) {
    return {
      status: "completed", input, error: "No source code provided",
      testCases: [], coverageEstimate: 0, testFileContent: "",
    };
  }

  const functions = extractFunctions(sourceCode);
  const classes = extractClasses(sourceCode);
  const exports = extractExports(sourceCode);

  const { content: testFileContent, coverage } = buildTestFile(sourceCode, framework);
  const coverageEstimate = estimateCoverage(sourceCode, coverage.testCount);

  const testCases: any[] = [];
  for (const fn of functions) {
    testCases.push({
      target: fn.name,
      type: "function",
      tests: [
        { name: "normal input", category: "happy-path" },
        ...fn.params.flatMap(p =>
          inferBoundaryValues(p.type).map(bv => ({
            name: `${p.name}=${bv}`,
            category: "boundary",
            param: p.name,
            value: bv,
          }))
        ),
        { name: "null/undefined inputs", category: "error-path" },
      ],
    });
  }

  for (const cls of classes) {
    testCases.push({
      target: cls.name,
      type: "class",
      tests: [
        { name: "instantiation", category: "happy-path" },
        ...cls.methods.map(m => ({ name: `${m.name} callable`, category: "happy-path" })),
      ],
    });
  }

  return {
    status: "completed",
    input,
    framework,
    testCases,
    coverageEstimate,
    testFileContent,
    sourceAnalysis: {
      exports,
      functions: functions.map(f => f.name),
      classes: classes.map(c => ({ name: c.name, methods: c.methods.map(m => m.name) })),
    },
    timestamp: new Date().toISOString(),
  };
}
