import express from "express";
import { saveOrder } from "../db/orders";

export const router = express.Router();

router.post("/orders", async (req, res) => {
  try {
    saveOrder(req.body);
    res.status(201).json({ ok: true });
  } catch (err) {
    res.status(500).json({ error: "could not save order" });
  }
});
