import { createFileRoute, Link } from "@tanstack/react-router";
import { useQuery } from "convex/react";
import { api } from "convex/_generated/api";
import type { Id } from "convex/_generated/dataModel";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import {
  Clock,
  Loader2,
  CheckCircle,
  XCircle,
  Download,
  ArrowLeft,
  FileText,
  Check,
  X,
} from "lucide-react";

export const Route = createFileRoute("/jobs/$jobId")({
  component: JobStatusPage,
});

function JobStatusPage() {
  const { jobId } = Route.useParams();
  const job = useQuery(api.jobs.get, { jobId: jobId as Id<"jobs"> });

  if (job === undefined) {
    return (
      <div className="flex items-center justify-center py-12">
        <Loader2 className="h-8 w-8 animate-spin text-gray-400" />
      </div>
    );
  }

  if (job === null) {
    return (
      <div className="text-center py-12">
        <XCircle className="h-12 w-12 text-red-500 mx-auto mb-4" />
        <p className="text-red-600 font-medium">Job not found</p>
        <Link to="/">
          <Button variant="link" className="mt-4">
            <ArrowLeft className="h-4 w-4 mr-2" />
            Go back
          </Button>
        </Link>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* File info */}
      <Card>
        <CardHeader>
          <div className="flex items-start gap-3">
            <FileText className="h-8 w-8 text-blue-600 mt-1" />
            <div>
              <CardTitle>{job.originalFilename}</CardTitle>
              <CardDescription>
                Uploaded {new Date(job.createdAt).toLocaleString()}
              </CardDescription>
            </div>
          </div>
        </CardHeader>
      </Card>

      {/* Status */}
      <Card>
        <CardContent className="py-6">
          <StatusDisplay status={job.status} progress={job.progress} />

          {job.status === "completed" && job.outputUrl && (
            <div className="mt-6">
              <a href={job.outputUrl} download>
                <Button variant="success" size="lg" className="w-full">
                  <Download className="h-5 w-5 mr-2" />
                  Download Accessible PDF
                </Button>
              </a>
            </div>
          )}

          {job.status === "failed" && job.error && (
            <div className="mt-6 bg-red-50 border border-red-200 rounded-lg p-4">
              <p className="font-medium text-red-800">{job.error.code}</p>
              <p className="text-red-700 mt-1">{job.error.message}</p>
              {job.error.details && (
                <pre className="mt-2 text-xs text-red-600 overflow-auto whitespace-pre-wrap">
                  {job.error.details}
                </pre>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Results */}
      {job.status === "completed" && job.result && (
        <Card>
          <CardHeader>
            <CardTitle className="text-lg">Results</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="grid grid-cols-2 gap-4 text-sm mb-6">
              {job.result.title && (
                <div className="col-span-2">
                  <span className="text-gray-500">Title:</span>
                  <span className="ml-2 text-gray-900 font-medium">
                    {job.result.title}
                  </span>
                </div>
              )}
              <div>
                <span className="text-gray-500">Elements processed:</span>
                <span className="ml-2 text-gray-900 font-medium">
                  {job.result.elementsProcessed}
                </span>
              </div>
              <div>
                <span className="text-gray-500">MCIDs created:</span>
                <span className="ml-2 text-gray-900 font-medium">
                  {job.result.mcidsCreated}
                </span>
              </div>
              <div>
                <span className="text-gray-500">Links tagged:</span>
                <span className="ml-2 text-gray-900 font-medium">
                  {job.result.linksCreated}
                </span>
              </div>
              <div>
                <span className="text-gray-500">Bookmarks added:</span>
                <span className="ml-2 text-gray-900 font-medium">
                  {job.result.bookmarksAdded}
                </span>
              </div>
            </div>

            <h4 className="font-medium text-gray-900 mb-3">
              Accessibility Checks
            </h4>
            <div className="grid grid-cols-2 gap-2 text-sm">
              <VerificationItem
                label="Marked PDF"
                passed={job.result.verification.marked}
              />
              <VerificationItem
                label="Structure tree"
                passed={job.result.verification.structTree}
              />
              <VerificationItem
                label="MCIDs present"
                passed={job.result.verification.hasMcids}
              />
              <VerificationItem
                label="Nested lists"
                passed={job.result.verification.hasNestedLists}
              />
              <VerificationItem
                label="Table structure"
                passed={job.result.verification.hasTableStructure}
              />
              <VerificationItem
                label="Alt text"
                passed={job.result.verification.hasAltText}
              />
              <VerificationItem
                label="Tagged links"
                passed={job.result.verification.hasTaggedLinks}
              />
              <VerificationItem
                label="Bookmarks/Outlines"
                passed={job.result.verification.outlines}
              />
              {job.result.verification.lang && (
                <div className="flex items-center gap-2 text-gray-600">
                  <Check className="h-4 w-4 text-green-600" />
                  Language: {job.result.verification.lang}
                </div>
              )}
            </div>
          </CardContent>
        </Card>
      )}

      {/* Back link */}
      <Link to="/">
        <Button variant="outline">
          <ArrowLeft className="h-4 w-4 mr-2" />
          Convert another PDF
        </Button>
      </Link>
    </div>
  );
}

function StatusDisplay({
  status,
  progress,
}: {
  status: string;
  progress?: { stage: string; message: string };
}) {
  const statusConfig = {
    pending: {
      icon: Clock,
      color: "text-yellow-600",
      bgColor: "bg-yellow-100",
      label: "Pending",
    },
    processing: {
      icon: Loader2,
      color: "text-blue-600",
      bgColor: "bg-blue-100",
      label: "Processing",
    },
    completed: {
      icon: CheckCircle,
      color: "text-green-600",
      bgColor: "bg-green-100",
      label: "Completed",
    },
    failed: {
      icon: XCircle,
      color: "text-red-600",
      bgColor: "bg-red-100",
      label: "Failed",
    },
  };

  const config = statusConfig[status as keyof typeof statusConfig];
  const Icon = config.icon;

  return (
    <div className="flex items-center gap-4">
      <div className={cn("p-3 rounded-full", config.bgColor)}>
        <Icon
          className={cn(
            "h-6 w-6",
            config.color,
            status === "processing" && "animate-spin"
          )}
        />
      </div>
      <div>
        <p className={cn("font-semibold text-lg", config.color)}>
          {config.label}
        </p>
        {status === "processing" && progress && (
          <p className="text-gray-600 text-sm">{progress.message}</p>
        )}
      </div>
    </div>
  );
}

function VerificationItem({
  label,
  passed,
}: {
  label: string;
  passed: boolean;
}) {
  return (
    <div className="flex items-center gap-2">
      {passed ? (
        <Check className="h-4 w-4 text-green-600" />
      ) : (
        <X className="h-4 w-4 text-red-500" />
      )}
      <span className={passed ? "text-gray-700" : "text-gray-500"}>
        {label}
      </span>
    </div>
  );
}
