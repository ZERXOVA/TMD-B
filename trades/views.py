
import csv
import io
from datetime import datetime, timezone as dt_timezone
from decimal import Decimal, InvalidOperation

from django.db import transaction
from rest_framework import generics, permissions, status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser, FormParser

from .models import Trade
from .serializers import TradeSerializer


class TradeListCreateView(generics.ListCreateAPIView):
    serializer_class = TradeSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Trade.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)


class TradeDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = TradeSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Trade.objects.filter(user=self.request.user)


def parse_exness_csv(uploaded_file):
    try:
        content = uploaded_file.read().decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(content))

        required = [
            "opening_time_utc",
            "closing_time_utc",
            "type",
            "lots",
            "symbol",
            "opening_price",
            "closing_price",
            "stop_loss",
            "take_profit",
            "commission",
            "swap",
            "profit",
        ]

        if not reader.fieldnames or not all(
            column in reader.fieldnames for column in required
        ):
            raise ValueError("Invalid Exness CSV format.")

        trades = []
        errors = []

        for row_number, row in enumerate(reader, start=2):
            try:
                def decimal_value(value, default=None):
                    if not value or not value.strip():
                        return default
                    return Decimal(value.strip())

                def utc_datetime(value):
                    value = datetime.fromisoformat(
                        value.strip().replace("Z", "+00:00")
                    )

                    if value.tzinfo is None:
                        value = value.replace(tzinfo=dt_timezone.utc)

                    return value.astimezone(dt_timezone.utc)

                direction = row["type"].strip().lower()

                if direction not in ("buy", "sell"):
                    raise ValueError("Invalid trade direction.")

                entry_time = utc_datetime(row["opening_time_utc"])
                exit_time = utc_datetime(row["closing_time_utc"])

                if exit_time < entry_time:
                    raise ValueError("Exit time precedes entry time.")

                lots = decimal_value(row["lots"])
                entry_price = decimal_value(row["opening_price"])
                exit_price = decimal_value(row["closing_price"])

                if lots <= 0 or entry_price <= 0 or exit_price <= 0:
                    raise ValueError("Invalid lots or price.")

                commission = decimal_value(row["commission"], Decimal("0"))
                swap = decimal_value(row["swap"], Decimal("0"))
                profit = decimal_value(row["profit"], Decimal("0"))

                trades.append({
                    "entry_time": entry_time,
                    "exit_time": exit_time,
                    "symbol": row["symbol"].strip(),
                    "direction": "LONG" if direction == "buy" else "SHORT",
                    "lots": lots,
                    "entry_price": entry_price,
                    "exit_price": exit_price,
                    "stop_loss": decimal_value(row["stop_loss"]),
                    "take_profit": decimal_value(row["take_profit"]),
                    "pnl": profit,
                    "fees": abs(commission) + abs(swap),
                    "setup": "",
                    "lesson": "",
                    "score": None,
                })

            except (ValueError, InvalidOperation, TypeError, KeyError) as error:
                errors.append({
                    "row": row_number,
                    "error": str(error),
                })

        return trades, errors

    except UnicodeDecodeError:
        raise ValueError("Please upload a valid UTF-8 CSV file.")


def find_duplicates(user, trades):
    seen = set()
    duplicates = []

    for trade in trades:
        key = (trade["entry_time"], trade["exit_time"])

        if key in seen:
            duplicates.append(trade)
            continue

        seen.add(key)

        exists = Trade.objects.filter(
            user=user,
            entry_time=trade["entry_time"],
            exit_time=trade["exit_time"],
        ).exists()

        if exists:
            duplicates.append(trade)

    return duplicates


class ExnessCSVPreviewView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        uploaded_file = request.FILES.get("file")

        if not uploaded_file:
            return Response(
                {"error": "Please upload a CSV file."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            trades, errors = parse_exness_csv(uploaded_file)
        except ValueError as error:
            return Response(
                {"error": str(error)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        duplicates = find_duplicates(request.user, trades)
        duplicate_ids = {id(trade) for trade in duplicates}

        preview = [
            {
                **{
                    key: str(value) if value is not None else None
                    for key, value in trade.items()
                    if key not in ("setup", "lesson", "score")
                },
                "duplicate": id(trade) in duplicate_ids,
            }
            for trade in trades
        ]

        return Response({
            "total": len(trades),
            "new_trades": len(trades) - len(duplicates),
            "duplicates": len(duplicates),
            "invalid": len(errors),
            "trades": preview,
            "errors": errors,
        })


class ExnessCSVImportView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        uploaded_file = request.FILES.get("file")

        if not uploaded_file:
            return Response(
                {"error": "Please upload a CSV file."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            trades, errors = parse_exness_csv(uploaded_file)
        except ValueError as error:
            return Response(
                {"error": str(error)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        imported = 0
        skipped = 0

        with transaction.atomic():
            for trade in trades:
                exists = Trade.objects.filter(
                    user=request.user,
                    entry_time=trade["entry_time"],
                    exit_time=trade["exit_time"],
                ).exists()

                if exists:
                    skipped += 1
                    continue

                Trade.objects.create(
                    user=request.user,
                    **trade,
                )

                imported += 1

        return Response({
            "message": "CSV import completed.",
            "imported": imported,
            "duplicates_skipped": skipped,
            "invalid": len(errors),
            "errors": errors,
        })
