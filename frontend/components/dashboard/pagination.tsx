import { ChevronLeft, ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { plural } from "@/lib/format";

export function Pagination({
  page,
  pageSize,
  total,
  noun,
  onChange,
}: {
  page: number;
  pageSize: number;
  total: number;
  noun: string;
  onChange: (page: number) => void;
}) {
  const pages = Math.max(Math.ceil(total / pageSize), 1);
  return (
    <nav
      aria-label="Pages"
      className="flex flex-wrap items-center justify-between gap-2 text-sm text-muted-foreground"
    >
      <span role="status">
        {plural(total, noun)}
        {pages > 1 && `, page ${page} of ${pages}`}
      </span>
      {(pages > 1 || page > 1) && (
        <span className="flex gap-2">
          <Button
            variant="outline"
            disabled={page <= 1}
            onClick={() => onChange(Math.min(page - 1, pages))}
          >
            <ChevronLeft aria-hidden /> Previous
          </Button>
          <Button
            variant="outline"
            disabled={page >= pages}
            onClick={() => onChange(page + 1)}
          >
            Next <ChevronRight aria-hidden />
          </Button>
        </span>
      )}
    </nav>
  );
}
