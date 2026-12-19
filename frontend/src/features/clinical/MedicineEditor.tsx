import { Plus, Trash2 } from "lucide-react";
import { Button } from "../../components/ui";
import type { Medicine } from "./encounterData";

export const blankMedicine = { name: "", dosage: "", frequency: "", duration: "", instructions: "" };
const fields = [
  { key: "name", label: "Medicine name", required: true },
  { key: "dosage", label: "Dosage", required: true },
  { key: "frequency", label: "Frequency", required: true },
  { key: "duration", label: "Duration (optional)", required: false },
  { key: "instructions", label: "Instructions (optional)", required: false },
] as const;

export default function MedicineEditor({ medicines, disabled, onChange }: {
  medicines: Medicine[]; disabled?: boolean; onChange: (medicines: Medicine[]) => void;
}) {
  return <>
    {medicines.map((row, index) => <fieldset className="clinical-entry" key={index} disabled={disabled}>
      <legend>Medicine {index + 1}</legend>
      <div className="clinical-field-grid">{fields.map(field => <label key={field.key}>{field.label}
        <input className="ds-control" required={field.required} value={row[field.key] ?? ""} maxLength={field.key === "instructions" ? 1000 : 240}
          onChange={event => onChange(medicines.map((medicine, position) =>
            position === index ? { ...medicine, [field.key]: event.target.value } : medicine))} />
      </label>)}</div>
      {medicines.length > 1 && <Button variant="ghost" aria-label={`Remove medicine ${index + 1}`}
        onClick={() => onChange(medicines.filter((_medicine, position) => position !== index))}>
        <Trash2 size={16} aria-hidden />Remove
      </Button>}
    </fieldset>)}
    <div><Button variant="outline" disabled={disabled || medicines.length >= 30} onClick={() => onChange([...medicines, blankMedicine])}>
      <Plus size={17} aria-hidden />Add medicine
    </Button></div>
  </>;
}
