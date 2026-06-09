import { Router, type IRouter } from "express";
import healthRouter from "./health.js";
import configRouter from "./config.js";
import brokerRouter from "./alpaca-broker.js";
import dataRouter   from "./alpaca-data.js";
import quantRouter  from "./alpaca-quant.js";

const router: IRouter = Router();

router.use(healthRouter);
router.use(configRouter);
router.use(brokerRouter);
router.use(dataRouter);
router.use(quantRouter);

export default router;
