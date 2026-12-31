"""The model that looks at plates and menus, played by fixed answers."""

from health_planner.service.eating_out import (
    MealAnswer,
    MenuAnswer,
    MenuDish,
    PlateAnswer,
    Said,
    Seen,
)
from health_planner.service.model_calls import Usage

USAGE = Usage("claude-haiku-5-5", 9000, 300)


def seen(dish: str, count: int = 1, size: str = "normal") -> Seen:
    return Seen.model_validate({"dish": dish, "count": count, "size": size})


def said(words: str, key: str | None, count: int | None = 1, **more: object) -> Said:
    base: dict[str, object] = {"options": [], "each": None, "size": "normal", "from_photo": False}
    return Said.model_validate({"words": words, "key": key, "count": count} | base | more)


class FixedDishes:
    """Sees the same plate and the same menu in every photo, and reads the same in every note."""

    def __init__(self) -> None:
        self.languages: list[str] = []
        self.asked: list[tuple[list[bytes], str]] = []
        self.eaten: MealAnswer | None = MealAnswer(
            foods=[
                said("some tacos", None, None, options=["taco_pork", "taco_beef"]),
                said("beer", "beer"),
                said("a tlacoyo", None),
            ]
        )
        self.on_plate: PlateAnswer | None = PlateAnswer(
            is_food=True,
            dishes=[seen("taco_pork", 3), seen("guacamole", size="small"), seen("beer")],
            unknown=["white sauce, on the side"],
        )
        self.on_menu: MenuAnswer | None = MenuAnswer(
            is_menu=True,
            dishes=[
                MenuDish(
                    name="Grilled chicken with salad",
                    price=165,
                    kcal=None,
                    made_of=[seen("chicken_grilled"), seen("salad_dressing")],
                ),
                MenuDish(
                    name="Burger with fries",
                    price=189,
                    kcal=1050,
                    made_of=[seen("cheeseburger"), seen("fries")],
                ),
                MenuDish(name="Pozole", price=130, kcal=None, made_of=[seen("pozole")]),
                MenuDish(name="House special", price=210, kcal=None, made_of=[]),
            ],
        )

    def meal(self, images: list[bytes], prompt: str) -> tuple[MealAnswer | None, Usage]:
        self.asked.append((images, prompt))
        return self.eaten, USAGE

    def plate(self, image: bytes, language: str) -> tuple[PlateAnswer | None, Usage]:
        self.languages.append(language)
        return self.on_plate, USAGE

    def menu(self, image: bytes, language: str) -> tuple[MenuAnswer | None, Usage]:
        self.languages.append(language)
        return self.on_menu, USAGE
