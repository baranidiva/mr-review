package com.example.accounts;

import org.springframework.stereotype.Service;

@Service
public class AccountService {

    private final AccountRepository repository;

    public AccountService(AccountRepository repository) {
        this.repository = repository;
    }

    public Account get(long id) {
        return repository.findById(id).orElseThrow();
    }
}
