"""Seed the database with realistic demo data.

Usage:
    python manage.py seed_data --items 50
    python manage.py seed_data --flush          # wipe existing data first
"""

import random

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from faker import Faker

from accounts.models import Workspace
from inventory.models import Category, Item, MovementLog

CATEGORIES = [
    ("Herramientas Eléctricas", "#f97316"),
    ("Herramientas de Mano", "#6366f1"),
    ("Equipos de Medición", "#0ea5e9"),
    ("Seguridad", "#ef4444"),
    ("Audio y Video", "#a855f7"),
    ("Almacenamiento", "#10b981"),
]

TOOL_NAMES = [
    "Taladro percutor",
    "Martillo de claws",
    "Multímetro digital",
    "Sierra circular",
    "Destornillador",
    "Lijadora orbital",
    "Nivel láser",
    "Amoladora",
    "Juego de destornilladores",
    "Cinta métrica",
    "Pelacables",
    "Compresor de aire",
    "Generador portátil",
    "Soldadora inverter",
    "Esmeriladora",
]

STATUSES = ["available", "in_use", "maintenance", "lost"]
ASSIGNEES = ["Bastián", "Camila", "Javiera", "Matías", "Sofía", "Tomás", ""]


class Command(BaseCommand):
    help = "Generate demo users, categories, items and movement history."

    def add_arguments(self, parser):
        parser.add_argument(
            "--items", type=int, default=50, help="Number of items to create."
        )
        parser.add_argument(
            "--users", type=int, default=3, help="Number of demo users to create."
        )
        parser.add_argument(
            "--flush",
            action="store_true",
            help="Delete existing inventory data before seeding.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        random.seed(42)
        fake = Faker(["es_ES"])
        User = get_user_model()

        if options["flush"]:
            self.stdout.write("Eliminando datos existentes...")
            MovementLog.objects.all().delete()
            Item.objects.all().delete()
            Category.objects.all().delete()
            Workspace.objects.all().delete()
            User.objects.filter(email__endswith="@example.com").delete()

        created_users = 0
        for index in range(options["users"]):
            email = f"demo{index + 1}@example.com"
            user, created = User.objects.get_or_create(
                email=email,
                defaults={
                    "full_name": fake.company(),
                    "is_staff": False,
                    "is_active": True,
                },
            )
            if created:
                user.set_password("demo12345")
                user.save()
                created_users += 1

            workspace, _ = Workspace.objects.get_or_create(
                owner=user, defaults={"name": f"Espacio de {user.full_name}"}
            )

            categories = []
            for name, color in CATEGORIES:
                category, _ = Category.objects.get_or_create(
                    workspace=workspace, name=name, defaults={"color_hex": color}
                )
                categories.append(category)

            for _ in range(options["items"]):
                item = Item.objects.create(
                    workspace=workspace,
                    category=random.choice(categories),
                    name=f"{random.choice(TOOL_NAMES)} {fake.word().capitalize()}",
                    sku_or_serial=fake.bothify(text="SN-####-####-??"),
                    quantity=random.randint(1, 12),
                    status=random.choice(STATUSES),
                    assigned_to=random.choice(ASSIGNEES),
                    notes=fake.sentence(nb_words=8),
                )
                MovementLog.objects.create(
                    item=item,
                    action=MovementLog.Action.CREATED,
                    new_qty=item.quantity,
                    user=user,
                )

        self.stdout.write(
            self.style.SUCCESS(
                f"Listo: {options['users']} espacio(s) de trabajo y "
                f"{options['items']} ítems por espacio creados."
            )
        )
        self.stdout.write(
            "Usuarios de prueba: demo1@example.com / demo2@example.com "
            "(contraseña: demo12345)"
        )
