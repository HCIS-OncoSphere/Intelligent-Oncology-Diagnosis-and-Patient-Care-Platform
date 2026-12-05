"""Seed the MONAI lung_nodule_ct_detection v0.6.9 model registry entry (idempotent)."""
from django.core.management.base import BaseCommand

from cdss.models import AIModel


class Command(BaseCommand):
    help = "Register the pretrained MONAI lung_nodule_ct_detection v0.6.9 model in AIModel."

    def handle(self, *args, **opts):
        model, created = AIModel.objects.update_or_create(
            version_tag="v0.6.9",
            defaults={
                "name": "lung_nodule_ct_detection",
                "framework": "MONAI (RetinaNet)",
                "dataset_name": "LUNA16 / LIDC-IDRI (20-patient split, 6-patient pilot eval)",
                "license": "Apache-2.0",
                "confidence_threshold": 0.5,
                "split_info": {
                    "split_unit": "patient",
                    "train": 14,
                    "val": 3,
                    "test": 3,
                    "target_spacing_mm": [0.703125, 0.703125, 1.25],
                    "test_patients": ["LIDC-IDRI-0229", "LIDC-IDRI-0026", "LIDC-IDRI-0090"],
                },
                "metrics_json": {
                    "mAP_IoU_0.10_0.50_0.05_MaxDet_100": 0.852,
                    "AP_IoU_0.10_MaxDet_100": 0.858,
                    "mAR_IoU_0.10_0.50_0.05_MaxDet_100": 0.998,
                    "AR_IoU_0.10_MaxDet_100": 1.0,
                },
            },
        )
        verb = "Registered" if created else "Updated"
        self.stdout.write(self.style.SUCCESS(f"{verb} AIModel: {model}"))
