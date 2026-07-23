import { describe, it, expect } from "vitest";
import { processItem } from "../src/core.js";

describe("test-generator-workflow", () => {
  it("processItem returns result", async () => {
    const r = await processItem();
    expect(r).toBeDefined();
  });
});
