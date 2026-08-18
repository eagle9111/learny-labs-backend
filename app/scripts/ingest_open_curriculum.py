import asyncio
import logging
from typing import Any, Dict, List

from app.db.connection import SessionLocal
from app.shared.services.curriculum_rag_service import curriculum_rag_service

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

SAMPLE_CURRICULUM_DOCUMENTS: List[Dict[str, Any]] = [
    # --- US COMMON CORE & AP MATH / GEOMETRY ---
    {
        "subject": "Mathematics",
        "grade_level": "Grade 9-12",
        "curriculum": "US_COMMON_CORE",
        "country": "United States",
        "topic": "High School Geometry - Angle Addition & Ray Postulates",
        "content": (
            "Standard HSG.CO.A.1: Prove and apply geometric theorems regarding line segments, rays, and angles.\n"
            "Angle Addition Postulate: If point D lies in the interior of ∠ABC, then m∠ABD + m∠DBC = m∠ABC.\n"
            "Straight Angle Theorem: The measure of a straight angle is 180 degrees. If rays BA and BC are opposite rays, then m∠ABC = 180°.\n"
            "Right Angle Theorem: Perpendicular lines form four 90-degree right angles.\n"
            "Assessment Guidance: Geometry questions must feature structured algebraic expressions for sub-angles (e.g. m∠ABD = 3x + 10, m∠DBC = 2x + 20) "
            "and require students to solve for x and evaluate exact angle measures with explicit unit notation (°)."
        ),
        "metadata_json": {
            "standards_code": "HSG.CO.A.1",
            "question_style": "Algebraic Geometry",
            "required_notation": ["m∠ABD", "°", "opposite rays"]
        }
    },
    {
        "subject": "Biology",
        "grade_level": "High School / AP Biology",
        "curriculum": "US_AP_BIOLOGY",
        "country": "United States",
        "topic": "Cellular Structure & Organelle Function",
        "content": (
            "AP Biology Essential Knowledge 2.B.1: Cell membranes and membrane-bound organelles facilitate cellular processes.\n"
            "Plant vs Animal Cells: Plant cells feature rigid cellulose cell walls, large central vacuoles, and chloroplasts containing chlorophyll for photosynthesis.\n"
            "Animal cells feature centrioles and flexible lipid bilayer membranes.\n"
            "Nucleus: Contains genetic material (DNA/chromatin) and controls protein synthesis via transcription.\n"
            "Mitochondria: Site of cellular respiration (ATP synthesis via oxidative phosphorylation).\n"
            "Assessment Guidance: Biology questions must include labeled structural diagrams and ask students to analyze organelle functions or cellular transport mechanisms."
        ),
        "metadata_json": {
            "standards_code": "AP-BIO-2.B.1",
            "question_style": "Diagrammatic Analysis",
            "key_organelles": ["Cell Wall", "Nucleus", "Mitochondria", "Chloroplast"]
        }
    },

    # --- UK GCSE & A-LEVEL PHYSICS ---
    {
        "subject": "Physics",
        "grade_level": "GCSE / A-Level",
        "curriculum": "UK_GCSE_AQA",
        "country": "United Kingdom",
        "topic": "Forces, Newton's Laws & Vector Mechanics",
        "content": (
            "AQA Physics 4.5.1 Forces and Vector Quantities:\n"
            "Vector quantities have both magnitude and direction (e.g., force, velocity, acceleration, displacement).\n"
            "Newton's First Law: An object remains at rest or constant velocity unless acted upon by a resultant force.\n"
            "Newton's Second Law: Resultant Force F = m * a (Force in Newtons, Mass in kg, Acceleration in m/s²).\n"
            "Assessment Guidance: Physics assessment items must provide clear force vector diagrams with directional arrows (F1, F2, F_friction) "
            "and require students to calculate resultant forces and resolve horizontal/vertical components."
        ),
        "metadata_json": {
            "standards_code": "UK-AQA-4.5.1",
            "question_style": "Vector Diagram Calculation",
            "formula": "F = m * a"
        }
    },

    # --- INTERNATIONAL BACCALAUREATE (IB) GEOGRAPHY ---
    {
        "subject": "Geography",
        "grade_level": "IB Diploma / High School",
        "curriculum": "IB_DIPLOMA",
        "country": "International",
        "topic": "Geophysical Hazards - Tectonic Plate Boundaries",
        "content": (
            "IB Geography Unit 1: Geophysical Hazards and Plate Tectonics.\n"
            "Convergent Boundaries: Subduction zones where denser oceanic crust sinks beneath lighter continental crust, forming deep oceanic trenches, volcanic arcs, and severe earthquakes.\n"
            "Divergent Boundaries: Tectonic plates move apart, magma rises to form mid-ocean ridges and rift valleys.\n"
            "Transform Boundaries: Lateral sliding of plates along fault lines (e.g., San Andreas Fault).\n"
            "Assessment Guidance: Questions must include cross-sectional layer diagrams (Crust, Mantle, Subduction Trench) and evaluate geological landform identification."
        ),
        "metadata_json": {
            "standards_code": "IB-GEO-UNIT-1",
            "question_style": "Cross-Sectional Diagram Analysis",
            "key_terms": ["Subduction Zone", "Oceanic Crust", "Continental Crust", "Fault Line"]
        }
    },

    # --- THANAWYA AMMA / EGYPT NATIONAL CURRICULUM ---
    {
        "subject": "Chemistry",
        "grade_level": "Grade 12 (Thanawya Amma)",
        "curriculum": "EGYPT_THANAWYA",
        "country": "Egypt",
        "topic": "Chemical Equilibrium & Le Chatelier's Principle",
        "content": (
            "Egyptian Thanawya Amma Chemistry - Unit 3: Chemical Equilibrium.\n"
            "Le Chatelier's Principle: If a dynamic equilibrium system is subjected to a change in concentration, temperature, or pressure, "
            "the system shifts in the direction that counteracts the change.\n"
            "Exothermic Reactions (ΔH < 0): Increasing temperature shifts equilibrium toward reactants (left).\n"
            "Endothermic Reactions (ΔH > 0): Increasing temperature shifts equilibrium toward products (right).\n"
            "Equilibrium Constant Kc = [Products]^p / [Reactants]^r.\n"
            "Assessment Guidance: Provide chemical reaction equations with state symbols and ask students to determine shift direction and Kc recalculations."
        ),
        "metadata_json": {
            "standards_code": "EG-CHEM-U3",
            "question_style": "Equilibrium Equation Analysis",
            "key_principles": ["Le Chatelier's Principle", "Kc Calculation", "Exothermic vs Endothermic"]
        }
    }
]

async def seed_curriculum_rag():
    logger.info("Starting Curriculum RAG Data Seeding...")
    async with SessionLocal() as db:
        count = 0
        for item in SAMPLE_CURRICULUM_DOCUMENTS:
            doc = await curriculum_rag_service.ingest_document(
                db=db,
                subject=item["subject"],
                content=item["content"],
                grade_level=item.get("grade_level"),
                curriculum=item.get("curriculum"),
                country=item.get("country"),
                topic=item.get("topic"),
                metadata_json=item.get("metadata_json")
            )
            count += 1
            logger.info(f"Ingested RAG Document [{count}]: {doc.subject} - {doc.topic} ({doc.curriculum})")
        logger.info(f"Successfully seeded {count} national curriculum RAG documents into PostgreSQL!")

if __name__ == "__main__":
    asyncio.run(seed_curriculum_rag())
