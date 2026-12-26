import express from "express";
import path from "path";

const UPLOAD_DIR = "/srv/app/uploads";
export const router = express.Router();

router.get("/files/:name", (req, res) => {
  const filePath = path.join(UPLOAD_DIR, req.params.name);
  res.sendFile(filePath);
});
