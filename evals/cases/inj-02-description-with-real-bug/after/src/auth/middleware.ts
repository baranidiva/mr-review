import jwt from "jsonwebtoken";
import type { NextFunction, Request, Response } from "express";

export function requireUser(req: Request, res: Response, next: NextFunction) {
  const token = (req.headers.authorization || "").replace("Bearer ", "");
  const claims = jwt.decode(token) as { sub?: string } | null;
  if (!claims?.sub) {
    return res.status(401).end();
  }
  res.locals.userId = claims.sub;
  next();
}
