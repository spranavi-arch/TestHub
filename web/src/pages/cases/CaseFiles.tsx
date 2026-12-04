import {
  Files,
  PendingFiles as Pending,
  uploadFiles,
  type Limit,
} from "../../components/Files";

export const MAX_CASE_FILES = 20;
const CASE_LIMIT: Limit = { max: MAX_CASE_FILES, noun: "A test case" };

/** Files picked for a case that isn't saved yet. The editor uploads them after the case is created. */
export function PendingFiles(props: {
  files: File[];
  onChange: (files: File[]) => void;
}) {
  return <Pending {...props} limit={CASE_LIMIT} />;
}

export const uploadCaseFiles = (caseId: string, files: File[]) =>
  uploadFiles("case", caseId, files);

/** Files on a saved case: listed with download links; editors can add and remove them. */
export function CaseFiles(props: {
  caseId: string;
  canEdit: boolean;
  compact?: boolean;
}) {
  const { caseId, ...rest } = props;
  return (
    <Files ownerType="case" ownerId={caseId} limit={CASE_LIMIT} {...rest} />
  );
}
