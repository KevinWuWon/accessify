import { mutation, query } from "./_generated/server";
import { v } from "convex/values";

/**
 * Create a new job with status "pending".
 * Called by the server when it receives a PDF upload.
 */
export const create = mutation({
  args: {
    originalFilename: v.string(),
  },
  handler: async (ctx, args) => {
    const jobId = await ctx.db.insert("jobs", {
      status: "pending",
      originalFilename: args.originalFilename,
      createdAt: Date.now(),
    });
    return jobId;
  },
});

/**
 * Update job status to "processing".
 * Called by server when it starts processing the PDF.
 */
export const startProcessing = mutation({
  args: {
    jobId: v.id("jobs"),
  },
  handler: async (ctx, args) => {
    await ctx.db.patch(args.jobId, {
      status: "processing",
      startedAt: Date.now(),
      progress: {
        stage: "starting",
        message: "Starting PDF processing...",
      },
    });
  },
});

/**
 * Update progress during processing.
 * Called by server to report progress stages.
 */
export const updateProgress = mutation({
  args: {
    jobId: v.id("jobs"),
    stage: v.string(),
    message: v.string(),
  },
  handler: async (ctx, args) => {
    await ctx.db.patch(args.jobId, {
      progress: {
        stage: args.stage,
        message: args.message,
      },
    });
  },
});

/**
 * Mark job as completed with output URL and results.
 * Called by server after successful processing.
 */
export const complete = mutation({
  args: {
    jobId: v.id("jobs"),
    outputUrl: v.string(),
    result: v.object({
      title: v.optional(v.string()),
      elementsProcessed: v.number(),
      mcidsCreated: v.number(),
      linksCreated: v.number(),
      bookmarksAdded: v.number(),
      verification: v.object({
        marked: v.boolean(),
        structTree: v.boolean(),
        hasMcids: v.boolean(),
        hasNestedLists: v.boolean(),
        hasTableStructure: v.boolean(),
        hasAltText: v.boolean(),
        hasTaggedLinks: v.boolean(),
        outlines: v.boolean(),
        lang: v.optional(v.string()),
        title: v.optional(v.string()),
      }),
    }),
  },
  handler: async (ctx, args) => {
    await ctx.db.patch(args.jobId, {
      status: "completed",
      completedAt: Date.now(),
      outputUrl: args.outputUrl,
      result: args.result,
      progress: undefined,
    });
  },
});

/**
 * Mark job as failed with error details.
 * Called by server when processing fails.
 */
export const fail = mutation({
  args: {
    jobId: v.id("jobs"),
    code: v.string(),
    message: v.string(),
    details: v.optional(v.string()),
  },
  handler: async (ctx, args) => {
    await ctx.db.patch(args.jobId, {
      status: "failed",
      completedAt: Date.now(),
      error: {
        code: args.code,
        message: args.message,
        details: args.details,
      },
      progress: undefined,
    });
  },
});

/**
 * Get a single job by ID.
 * Used by web frontend for real-time subscription.
 */
export const get = query({
  args: { jobId: v.id("jobs") },
  handler: async (ctx, args) => {
    return await ctx.db.get(args.jobId);
  },
});

/**
 * List recent jobs, most recent first.
 */
export const listRecent = query({
  args: { limit: v.optional(v.number()) },
  handler: async (ctx, args) => {
    const limit = args.limit ?? 10;
    return await ctx.db
      .query("jobs")
      .withIndex("by_createdAt")
      .order("desc")
      .take(limit);
  },
});
