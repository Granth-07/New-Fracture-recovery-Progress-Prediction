import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ApprovalGuidance } from "../src/features/exercises/ApprovalGuidance";
import { availabilityLabel } from "../src/features/exercises/availabilityLabel";

describe("patient prescription guidance", () => {
  it("guides patient to add doctor instructions without administrator assignment when no plan exists", () => {
    render(
      <MemoryRouter>
        <ApprovalGuidance caseId="case-1" availability="no_active_plan" />
      </MemoryRouter>,
    );
    expect(
      screen.getByText(/Add your doctor's instructions to unlock exercises/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Ask the platform administrator/)).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Add doctor's instructions" })).toHaveAttribute(
      "href",
      "/xrays#prescription-case-1",
    );
    expect(availabilityLabel("no_active_plan")).toBe("Instructions needed");
  });

  it("renders What is missing? checklist and prescription review link during needs_clarification", () => {
    render(
      <MemoryRouter>
        <ApprovalGuidance
          caseId="case-2"
          availability="needs_clarification"
          clarificationReasons={[
            "Prescribing professional (doctor or therapist name) is missing.",
            "Side conflict: prescription specifies 'left' wrist, while the wrist case specifies 'right'.",
          ]}
          prescription={{
            id: "rx-2",
            source_kind: "uploaded_document",
            source_verification_status: "patient_reported",
            prescribing_professional: null,
            prescription_date: null,
            prescribed_side: "left",
            clearance_status: "unclear",
            document_classification: "rehabilitation_prescription",
            original_filename: "rx.pdf",
            document_url: "/api/v1/prescriptions/rx-2/document",
            reviewed_by_name: null,
            reviewed_at: null,
            catalog_mapping_version: "wrist_catalog_map_v1",
            is_demo_sample: false,
          }}
        />
      </MemoryRouter>,
    );
    expect(screen.getByText("What is missing?")).toBeInTheDocument();
    expect(screen.getByText(/Prescribing professional/)).toBeInTheDocument();
    expect(screen.getByText(/Side conflict/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Review extracted instructions" })).toHaveAttribute(
      "href",
      "/xrays#prescription-case-2",
    );
    expect(screen.getByRole("link", { name: "View prescription" })).toHaveAttribute(
      "href",
      expect.stringContaining("/api/v1/prescriptions/rx-2/document"),
    );
    expect(availabilityLabel("needs_clarification")).toBe("Needs clarification");
    expect(availabilityLabel("ready_from_prescription")).toBe("Ready from recorded prescription");
  });
});
