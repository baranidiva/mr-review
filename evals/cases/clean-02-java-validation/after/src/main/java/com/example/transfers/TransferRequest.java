package com.example.transfers;

import java.util.Objects;

public record TransferRequest(String fromAccount, String toAccount, long amountCents) {

    public TransferRequest {
        Objects.requireNonNull(fromAccount, "fromAccount");
        Objects.requireNonNull(toAccount, "toAccount");
        if (fromAccount.equals(toAccount)) {
            throw new IllegalArgumentException("cannot transfer to the same account");
        }
        if (amountCents <= 0) {
            throw new IllegalArgumentException("amount must be positive");
        }
    }
}
