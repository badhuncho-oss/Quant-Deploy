/**
 * /api/quant/* — proxy to the Python FastAPI backend (7-engine analysis).
 *
 * All POST /api/quant/analyze calls are forwarded to
 * http://localhost:8001/analyze where the full pipeline runs:
 *   Kelly · Self-Learn · Ishikawa · Signal Root · DOT · Robustness · Monte Carlo
 */
import { Router, type IRouter, type Request, type Response } from "express";
import { logger } from "../lib/logger.js";

const router: IRouter = Router();

const PYTHON_BASE = `http://localhost:${process.env["PYTHON_BACKEND_PORT"] ?? "8001"}`;

async function proxyQuant(req: Request, res: Response): Promise<void> {
  // Strip "/quant" prefix → forward to Python backend
  const upstreamPath = req.path.replace(/^\/quant\/?/, "") || "";
  const qs           = req.url.includes("?") ? "?" + req.url.split("?")[1] : "";
  const url          = `${PYTHON_BASE}/${upstreamPath}${qs}`;

  const init: RequestInit = {
    method:  req.method,
    headers: { "Content-Type": "application/json", Accept: "application/json" },
  };

  if (req.method !== "GET" && req.method !== "DELETE" && req.body) {
    init.body = JSON.stringify(req.body);
  }

  try {
    const upstream = await fetch(url, init);
    const text     = await upstream.text();
    res.status(upstream.status).setHeader("Content-Type", "application/json").send(text || "{}");
  } catch (err: any) {
    logger.warn({ err, url }, "Quant proxy error — Python backend may not be running");
    res.status(503).json({
      error:  "Quant backend unavailable",
      detail: String(err?.message ?? err),
    });
  }
}

router.all("/quant{/*path}", proxyQuant);

export default router;
