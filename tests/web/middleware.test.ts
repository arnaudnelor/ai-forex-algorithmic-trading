import { afterEach, describe, expect, it } from "vitest";
import middleware from "../../middleware";

afterEach(() => {
  delete process.env.DASHBOARD_PASSWORD;
});

describe("password gate", () => {
  it("is open when no password is configured", () => {
    const r = middleware(new Request("https://x.test/")) as Response;
    expect(r.headers.get("x-middleware-next")).toBe("1");
  });
  it("challenges, rejects wrong and accepts right credentials", () => {
    process.env.DASHBOARD_PASSWORD = "s3cret";
    expect((middleware(new Request("https://x.test/")) as Response).status).toBe(401);
    const bad = new Request("https://x.test/", { headers: { authorization: "Basic " + btoa("trader:nope") } });
    expect((middleware(bad) as Response).status).toBe(401);
    const good = new Request("https://x.test/", { headers: { authorization: "Basic " + btoa("trader:s3cret") } });
    expect((middleware(good) as Response).headers.get("x-middleware-next")).toBe("1");
  });
});
