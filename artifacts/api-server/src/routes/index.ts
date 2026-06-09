import { Router, type IRouter } from "express";
import healthRouter from "./health.js";
import configRouter from "./config.js";
import brokerRouter from "./alpaca-broker.js";
import dataRouter   from "./alpaca-data.js";

const router: IRouter = Router();

router.use(healthRouter);
router.use(configRouter);
router.use(brokerRouter);
router.use(dataRouter);

export default router;
