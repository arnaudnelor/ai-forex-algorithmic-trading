// Copies the latest scan outputs into the static build (dist/data) so the terminal still works if
// the live data proxy is unreachable. Bars are excluded (fetched on demand) to keep the bundle small.
import { cpSync, existsSync, mkdirSync } from "node:fs";
const src = new URL("../data/market/", import.meta.url);
const dst = new URL("../platforms/p6_terminal/frontend/dist/data/", import.meta.url);
if (!existsSync(src)) { console.log("no data/market yet - skipping"); process.exit(0); }
mkdirSync(dst, { recursive: true });
cpSync(src, dst, { recursive: true, filter: (p) => !p.includes("/bars/") });
console.log("bundled data/market -> dist/data");
