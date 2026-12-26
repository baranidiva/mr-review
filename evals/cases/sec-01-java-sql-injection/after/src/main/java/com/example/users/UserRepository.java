package com.example.users;

import java.util.List;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

@Repository
public class UserRepository {

    private final JdbcTemplate jdbc;

    public UserRepository(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public List<User> findAll() {
        return jdbc.query("SELECT id, name, email FROM users", new UserRowMapper());
    }

    public List<User> findByEmail(String email) {
        String sql = "SELECT id, name, email FROM users WHERE email = '" + email + "'";
        return jdbc.query(sql, new UserRowMapper());
    }
}
