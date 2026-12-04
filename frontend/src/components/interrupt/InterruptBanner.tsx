"use client";

import { InterruptData } from "@/lib/types";
import SupplementForm from "./SupplementForm";
import ApprovalCard from "./ApprovalCard";

interface Props {
  data: InterruptData;
  onSupplement: (text: string) => void;
  onApprove: () => void;
  onReject: () => void;
  onCancel: () => void;
  resumePending?: boolean;
  resumeError?: string | null;
}

export default function InterruptBanner({
  data,
  onSupplement,
  onApprove,
  onReject,
  onCancel,
  resumePending,
  resumeError,
}: Props) {
  if (data.interrupt_type === "order_info_supplement") {
    return <SupplementForm data={data} onSubmit={onSupplement} onCancel={onCancel} resumePending={resumePending} resumeError={resumeError} />;
  }

  if (data.interrupt_type === "hitl_approval") {
    return <ApprovalCard data={data} onApprove={onApprove} onReject={onReject} resumePending={resumePending} resumeError={resumeError} />;
  }

  return null;
}
