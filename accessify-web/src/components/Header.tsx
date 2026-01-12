import { Link } from "@tanstack/react-router";
import { FileText } from "lucide-react";

export default function Header() {
  return (
    <header className="bg-white border-b border-gray-200 shadow-sm">
      <div className="max-w-4xl mx-auto px-4 py-4">
        <Link to="/" className="flex items-center gap-2 hover:opacity-80">
          <FileText className="h-8 w-8 text-blue-600" />
          <div>
            <h1 className="text-2xl font-bold text-gray-900">Accessify</h1>
            <p className="text-sm text-gray-600">
              Convert PDFs to accessible documents
            </p>
          </div>
        </Link>
      </div>
    </header>
  );
}
