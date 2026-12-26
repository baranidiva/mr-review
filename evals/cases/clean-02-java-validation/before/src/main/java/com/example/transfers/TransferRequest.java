package com.example.transfers;

public record TransferRequest(String fromAccount, String toAccount, long amountCents) {
}
