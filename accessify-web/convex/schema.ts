import { defineSchema, defineTable } from "convex/server";
import { v } from "convex/values";

export default defineSchema({
  jobs: defineTable({
    status: v.union(
      v.literal("pending"),
      v.literal("processing"),
      v.literal("completed"),
      v.literal("failed")
    ),
    originalFilename: v.string(),
    outputUrl: v.optional(v.string()),
    createdAt: v.number(),
    startedAt: v.optional(v.number()),
    completedAt: v.optional(v.number()),
    progress: v.optional(
      v.object({
        stage: v.string(),
        message: v.string(),
      })
    ),
    result: v.optional(
      v.object({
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
      })
    ),
    error: v.optional(
      v.object({
        code: v.string(),
        message: v.string(),
        details: v.optional(v.string()),
      })
    ),
  }).index("by_createdAt", ["createdAt"]),
});
